"""``scale ask``: a fixed answer loop for one question about one scale-catal graph, a few model calls in all (docs/answering.md,
"scale ask").

The model never calls a tool. Code does the reading and the checking; the model writes a plan and then an answer:

1. **Context, in code.** An evidence search for the question (the graph's evidence index, kept by the toolkit), a digest
   of the schema as this graph uses it (labels with their counts and properties, the link patterns between labels, the
   units in use) and the worked plans whose questions are closest to this one (the catalysis competency questions and
   the graph folder's own ``queries/`` and ``use-cases/``). Each is a deterministic function of the graph and the
   question.
2. **Plan (model call 1).** One query plan in SCALE's plan language, as JSON.
3. **Run, in code.** The plan runs through SCALE's own executor (:func:`scale.pgraph_query.run`, on the toolkit's cached
   graph). A plan that does not run, or returns no rows, goes back to the model with ``scale graph explain``'s
   diagnostics (:func:`scale.grounding.explain`) and the rows each stage kept, at most ``max_revisions`` times.
4. **Answer (one model call).** From the returned rows only (at most the depth's ``rows``, picked across the sources by
   how close each is to the question, :func:`pick_rows`; with the result's counts, coverage, limitations and access), as typed claims, a lead and limits; code checks them and writes them in the
   cited form (:func:`scale.answering.render_answer` with ``style="cited"``: a prose lead and bullets with citation
   numbers given by code, a Limits line with the result's counts, numbered sources, the rows and how it was answered).
   A failed check goes back once with its failures.
5. **Absence, in code.** A final result with no rows is answered without a model: what the plan and the search found
   (nothing), in the wording "not found by these routes", with the plan and the search route that ran. A gap is never
   filled.

How much context and room the loop takes is one setting, ``depth`` (:data:`DEPTHS`): ``fast`` (the default) and
``thorough``, which gives the plan writer more search hits and worked plans and more revisions, the answer writer more
rows, and before an absence is
reported runs a second retrieval route in code (a keyword search over the whole graph's evidence for the question's
terms, :func:`second_route`), given to the reviser and reported in "How it was answered" and the absence's retrieval. The
depth travels in the step state, so the steps, :func:`ask`, ``scale ask --depth`` and the toolkit use the same numbers.
Deep answering, the query-graph skill's tool loop, is no part of this module.

So a question costs at most ``2 + max_revisions + 1`` model calls (5 fast, 7 thorough). ``model`` is any callable ``messages -> text`` (a list
of ``{"role", "content"}``, the first one the system's). :func:`messages_client` is the command line's default, and the
only code here that needs a model package (imported when it is called); the toolkit and the explorer need none. A
graph whose records are not public reaches the model only when the egress gate approves the endpoint
(:mod:`scale.egress`); otherwise nothing is sent and the gate's message is raised.

The loop is also a set of model-free steps (:func:`prepare`, :func:`run_plan`, :func:`finish`, or :func:`step` for
either of the last two) for a caller that calls its own model: the explorer page drives them in its worker (the toolkit
tool ``scale_ask_step``) and calls the reader's provider from the browser between them. :func:`ask` runs the same
steps, so both give the same answer for the same replies."""

from __future__ import annotations

import copy
import json
import math
import re
import time
from pathlib import Path
from typing import Any, Callable

from .util import ScaleError, load_yaml

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_ENDPOINT = "anthropic"      # the endpoint the default client sends to, as an egress policy names it
# The depths of the fixed loop: evidence hits (k) and worked plans shown to the plan writer, plan revisions after an
# error or an empty result, whether a second retrieval route runs before an absence is reported, and the rows (or
# groups) of the result the answer writer reads, picked by :func:`pick_rows`. Deep answering
# (the query-graph skill's tool loop) is not a depth of this loop.
DEPTHS: dict[str, dict[str, Any]] = {
    "fast": {"k": 8, "worked_plans": 3, "max_revisions": 2, "second_route": False, "rows": 40},
    "thorough": {"k": 16, "worked_plans": 5, "max_revisions": 4, "second_route": True, "rows": 100},
}
DEFAULT_DEPTH = "fast"
SEARCH_K = DEPTHS["fast"]["k"]                    # evidence hits shown to the plan writer (fast)
WORKED_PLANS = DEPTHS["fast"]["worked_plans"]     # worked plans shown to the plan writer (fast)
WIDE_K = 50                         # passages the second route (thorough) reads, by keyword, over the whole graph
WIDE_LISTED = 12                    # records of the second route listed to the reviser and the reader
WIDE_COMMON = 0.05                  # a question's word in more passages than this share is too common to search by
ROWS_SENT = DEPTHS["fast"]["rows"]                # rows (or groups) shown to the answer writer (fast)
PLAN_LIMIT = 5000                   # the rows a plan without an order returns here, for the writer's rows to be picked from
ROWS_SHOWN = 100                    # rows (or groups) in the answer's "Data" table
EVIDENCE_PER_ROW = 3
TEXT_CHARS = 300                    # a quote shown to a model, cut here
VALUE_CHARS = 1000                  # a returned text value (a claim's statement) shown to a model: whole in nearly every case
LABEL_PROPS = 24                    # properties listed per label in the digest
LINK_PATTERNS = 80                  # link patterns listed in the digest

Model = Callable[[list[dict]], str]

# ------------------------------------------------------------------------------------------------------------- prompts
PLAN_SYSTEM = """You write ONE query plan for SCALE's graph query executor, to answer a question from one scale-catal \
graph. You do not answer the question; code runs your plan and returns rows as reported, with evidence. Reply with the \
plan as one JSON object in a ```json block.

A plan:
{"question": "...", "match": {"label": "CatalyticTest", "as": "t", "where": [{"prop": "name", "op": "contains", \
"value": "copper"}]},
 "steps": [{"from": "t", "edge": "USES_CATALYST", "to": "CatalystSample", "as": "s"},
           {"from": "s", "edge": "HAS_FORMULATION", "to": "Catalyst", "as": "c"},
           {"from": "c", "edge": "HAS_COMPONENT", "to": "ChemicalSpecies", "as": "x", "where": [{"prop": "formula", \
"op": "eq", "value": "ZnO"}]},
           {"from": "t", "edge": "REPORTED_IN", "to": "Source", "as": "src", "optional": true}],
 "where": [{"var": "t", "prop": "temperature", "op": "le", "value": 250, "unit": "°C"}],
 "return": ["t.name", "t.temperature", "c.name"], "evidence": true}

- A step follows a link (direction: in | both for the reverse); `to` is one label (never a list) and includes the labels that are it; omit `to` for any \
label, as where the digest shows the edge reaching several (a component is a ChemicalSpecies in one source and a \
Material in the next); `edge: [A, B]` is either. `optional: true` keeps rows without the link.
- Ops: eq ne in contains matches lt le gt ge exists missing. Text ignores case except formulas (CO is not Co).
- Words no property holds: at the plan's top level (beside "match", not in it) "text": {"query": "...", "vars": ["<var>"], "min_score": 0.2} ranks records by their quotes; \
prefer a structured filter when the digest lists the property.
- What is or is not there: {"from": "x", "exists": [steps]} / {"from": "x", "absent": [steps]}. Counts and top k: \
"group_by": ["x"], "aggregate": [{"fn": "count_distinct", "var": "src", "as": "n"}], "order_by": [{"prop": "n", \
"desc": true}]. A date: "published_before": "1966-01-01".

Rules:
- A reaction the question names is a Reaction record: reach it by its link (a claim is ABOUT it, a test is OF_REACTION \
it) and filter by its name in the digest, not by words of the claim. For what is explained or concluded, take every kind \
of claim: a filter on claim_kind drops most of them.
- Use only the labels, edge types and properties the digest lists for this graph; a link only between the labels the \
digest shows it joins. Where several links lead from one label towards another (a test to its catalyst, through a \
sample or directly), follow the one with the largest count: the example's route may be rare in this graph.
- Keep units and bases apart: a numeric filter states its unit (compared only as spelled; "convert": true converts \
temperature, absolute pressure and time exactly, nothing else).
- A plan that compares or ranks values takes "comparison": "scientific" (it keeps units, bases, reference scales and \
contexts apart).
- A question about one result binds it with an `entries` step ({"from": "t", "entries": ["results"], "kind": \
"selectivity", "as": "r"}), so its value, product, assay and evidence are that result's: a yield never stands in for a \
selectivity.
- Return the properties the answer needs and set "evidence": true.
- Write no limit and no order_by unless the question asks for the highest, lowest, first or latest: when many rows \
match, code picks the ones the answer is written from, across the sources and closest to the question.
- A comparison of catalysts is read within each source: match every test of the reaction whose catalyst holds the \
component they share (not only those that also hold the other), and return the catalyst's name and composition, the \
conditions, the outcomes and the source, so that a source's series is whole.
- Every row is one combination of the records the plan binds, so a step only for context (a source's other tests beside \
its claims) repeats each record once per match: add only the steps the question needs.
"""

REVISE = """The plan {what}. Diagnostics from `scale graph explain` and the rows each stage kept:

{feedback}

Write the plan again (one JSON object in a ```json block). If the empty result is the true answer to the question as \
asked, send the same plan unchanged: never weaken the question to get rows."""

ANSWER_SYSTEM = """You write the answer to a question from the rows a SCALE query plan returned on a scale-catal graph. \
Every fact comes from the rows given; never add a value, a record, a reason or a typical value they do not hold. Reply \
with one JSON object in a ```json block:

{"lead": "one to three prose sentences of your own that answer the question from the rows",
 "lead_claims": [<the indexes of the claims the lead rests on, the first claim being 0>],
 "claims": [ ...typed claims, each checked by code against the graph... ],
 "limits": "one or two sentences: what the result does not cover, from its status, coverage and limitations"}

A row shows only the values its record holds: a returned property that is missing from it was not reported. Sources name \
one outcome differently (the CO converted to methanol is a conversion in one and a yield in the next): read them all.

Comparing catalysts: compare results of one source, for one outcome at the same conditions. Where two sources are set \
side by side, the same sentence says what differs (reactor, catalyst amount, space velocity, basis), and neither is \
called better. Name each catalyst by its composition as the row gives it, with the amount of each component, never as a \
first or second batch. Two names can be one catalyst (a composition "as in the preceding study"): never set it against \
itself. A trend is told with its ends and its turning point (the best and the worst composition), not its middle, and \
with what changes it (a heat treatment, the temperature).

A source named in series_cut is shown in part: call no value of it the best, highest or lowest without "of those read".

The lead answers the question first: the direction of the effect and where it is best, in at most three sentences, never a \
list of values. Before writing it, set the sources' findings beside each other. When they conflict (one source's best is \
near another's worst), the lead says so and the conditions that differ between them, as differences and not as the cause \
unless a source says it is.

The answer is shown as the lead, then one bullet per claim (its "says"), then a Limits line and the numbered sources. \
Code numbers the citations: each claim cites its evidence ("cite": "auto"), and the lead takes the citations of the \
claims named in lead_claims. Never write citation numbers, brackets, source ids or record ids in the lead, a says or \
the limits.

Claims, each with "says": one or two prose sentences for its bullet:
- {"kind": "value", "record": "<an id from a row's bound>", "path": "<the property without its variable, e.g. temperature>", "value": \
{<the row's value object, its value/lower/upper/unit/status/as_reported/basis copied exactly>}, "cite": "auto", \
"says": "..."}. For a bound result entry, record is the "<record>#<entry>" the row gives.
- {"kind": "relation", "from": "<id>", "edge": "<EDGE>", "to": "<id>", "cite": "auto", "says": "..."}: a link one of \
the plan's steps followed between two ids of one row.
- {"kind": "interpretation", "record": "<a Claim or Hypothesis id>", "status": "<its claim_status or \
hypothesis_status>", "attributed_to": "<the source id of its evidence>", "cite": "auto", "says": "<the authors' \
statement, in your words, framed as theirs>"}: what the authors read their results as showing.
- {"kind": "count", "value": N, "plan": "final", "var": "<a variable of the plan>", "says": "..."}: distinct records \
of a variable in the plan's rows (only when the limit did not cut them).
- {"kind": "own", "text": "...", "note": "how it was computed"}: your own computation, shown apart and labelled as yours.
A result is one value claim: its says names the catalyst with its composition and the conditions (temperature, pressure), \
which need no claims of their own. Write at most 16 claims, those that carry the answer, each says readable by itself.
Claims that make one point share a "point" number (one bullet: their sentences joined, their citations together).

Writing: plain prose sentences, no tables or headings. Give values as reported, with their units as written (the \
as_reported text), keeping units and bases apart. Frame what a source states or concludes as the source's ("the 1927 \
patent says ...", "the authors propose ..."), never as a finding of yours or of SCALE; say when a record is a report \
of earlier work. Every number in the lead or limits is one a claim holds: a value, a condition or composition of the \
result it names, a count, or a number of the statement an interpretation names. A number in an interpretation's says is one of its own statement, written in digits \
as there. A text that ends in "…" was cut: use what it says before the cut and never complete it. Never write that the \
graph lacks something: a part of the question the rows do not answer goes in limits as "not found by these routes". \
Code adds the result's counts to the Limits line, so write none, and the reminder that an absence is an absence in this graph, not in \
the literature. Your own extrapolation, if any, is an own claim."""

REPAIR = """The code check of your answer failed:

{failures}

Return the corrected JSON object (same form). Drop a claim the rows cannot support rather than change a value."""


# ------------------------------------------------------------------------------------------------------- the loaded graph
class _Loaded:
    """One graph and what its queries reuse: the document, its schema, the executor's graph and the evidence index.
    A path is read through the toolkit's cache (a long-running process loads and indexes a graph once)."""

    def __init__(self, tk, doc_or_path: Any):
        from . import pgraph_query
        self.tk = tk
        if isinstance(doc_or_path, dict):
            self.path, self.where = None, tk.workspace
            self.doc = doc_or_path
            self.spec = tk._doc_spec(self.doc, None)
            self.graph = pgraph_query.Graph(self.doc, self.spec)
            self._hit = None
            self._ix = None
        else:
            p = Path(doc_or_path).expanduser()
            self.path = str(p if p.is_absolute() else tk._path(str(p)))
            self.where = Path(self.path)
            if not self.where.exists():
                raise ScaleError(f"{doc_or_path}: no such graph (a file, or a folder of a graph kept as parts)")
            self._hit = tk._load(self.path)
            self.doc = self._hit["doc"]
            self.spec = tk._doc_spec(self.doc, None)
            g = self._hit["graphs"].get(id(self.spec))
            if g is None:
                g = self._hit["graphs"][id(self.spec)] = pgraph_query.Graph(self.doc, self.spec)
            self.graph = g

    def index(self):
        if self._hit is not None:
            return self.tk._index(self.path, self.doc, self._hit)
        if self._ix is None:
            self._ix = self.tk._index(None, self.doc)
        return self._ix

    def route(self) -> str:
        return "keyword-only" if getattr(self.index(), "keyword_only", False) else "hybrid"

    def search(self, query: str, k: int = 10, mode: str = "hybrid", published_before: Any = None) -> dict:
        """A search as scale_search returns it (one hit per quote), on this graph's index."""
        from . import pgraph
        from .pgraph_query import document_access
        from .passages import search_quotes
        nodes = self.graph.nodes
        years = {i: n["props"].get("year") for i, n in nodes.items() if n["label"] == "Source"}
        before = int(str(published_before)[:4]) if published_before else None
        where = (lambda it: years.get(it.get("source")) is not None and years[it["source"]] < before) if before else None

        def name_of(rid):
            rec = nodes.get(rid) or self.graph.links.get(rid)
            return (rec or {}).get("props", {}).get("name") or (rec or {}).get("type")
        ix = self.index()
        hits = search_quotes(ix, query, k=k, mode=mode, where=where, name_of=name_of)
        for h in hits:
            h["source_year"] = years.get(h.get("source"))
        return {"query": query, "mode": "keyword" if getattr(ix, "keyword_only", False) else mode, "hits": hits,
                "access": document_access(self.doc, pgraph.embargo_today())}

    def run(self, plan: dict) -> dict:
        from . import pgraph_query
        t = plan.get("text")
        res = pgraph_query.run(self.doc, self.spec, plan, self.index() if t else None, self.graph)
        if not isinstance(t, dict) or plan.get("group_by") or plan.get("order_by") or not isinstance(t.get("query"), str):
            return res
        # a text query reads quotes, and a graph need not hold any for most of its sources (a closed paper's text is not
        # in it): the records' own words are searched too. The plan then runs on the records either found, by their ids,
        # so that its counts, coverage and limitations are those of the rows it returns.
        match = plan.get("match") if isinstance(plan.get("match"), dict) else {}
        var = (t.get("vars") or [match.get("as", "self")])
        if len(var) != 1:                           # records of one variable; several are one query over them together
            return res
        rest = {k: v for k, v in plan.items() if k != "text"}
        wide = pgraph_query.run(self.doc, self.spec, {**rest, "limit": WORDED_ROWS}, None, self.graph).get("rows") or []
        quoted = {str(_bound((r.get("bound") or {}).get(var[0]))) for r in res.get("rows") or []}
        ids = sorted(quoted | {str(_bound(r["bound"].get(var[0]))) for r in _worded(self, {**t, "vars": var}, wide, set())})
        if len(ids) <= len(quoted) or any("#" in i or i not in self.graph.nodes for i in ids):
            return res
        ran = {**rest, "where": [*(plan.get("where") or []), {"var": var[0], "prop": "id", "op": "in", "value": ids}]}
        both = pgraph_query.run(self.doc, self.spec, ran, None, self.graph)
        return {**both, "plan": plan, "ran_as": ran, **({"search": res["search"]} if res.get("search") else {}),
                "limitations": [*(both.get("limitations") or []),
                                "The text query was matched to the records' own words as well as to their quotes."]}


# ------------------------------------------------------------------------------------------------- context, in code
_STOP = set("a an and any are as at be by can did do does for from had has have how in into is it its more most of on "
            "or over than that the their them these they this those to under was were what when where which while who "
            "whose why will with without".split())


def _words(text: str) -> set[str]:
    out = set()
    for w in re.findall(r"[A-Za-z0-9]+", text or ""):
        lw = w.lower()
        if len(lw) < 3 and not re.fullmatch(r"[A-Z][a-z]?\d*", w):
            continue
        if lw in _STOP:
            continue
        out.add(lw[:-1] if len(lw) > 4 and lw.endswith("s") and not lw.endswith("ss") else lw)
    return out


def search_hits(loaded: _Loaded, question: str, k: int = SEARCH_K) -> dict:
    """The evidence passages closest to the question: what records the graph holds about it, for the plan writer."""
    res = loaded.search(question, k=k)
    hits = []
    for h in res["hits"]:
        hits.append({"record": h.get("record"), "label": h.get("label"), "name": h.get("record_name"),
                     "source": h.get("source"), "locator": h.get("locator"),
                     **({"quote": _cut(h["text"])} if h.get("text") else {}),
                     **({"also": [a.get("record") for a in h["also"][:4]]} if h.get("also") else {})})
    return {"query": question, "search": loaded.route(), "hits": hits}


REACTIONS = 15                      # the reactions the digest names


def schema_digest(loaded: _Loaded) -> dict:
    """What the graph uses of its schema, from ``scale graph stats``: each label with its count, its properties (with
    how many records fill each, the units in use and an enumeration's values), and the link patterns between labels."""
    from . import pgraph
    st = pgraph.stats(loaded.doc)
    nodes = loaded.spec.get("nodes") or {}
    labels = {}
    for label, n in sorted(st["node_labels"].items(), key=lambda x: (-x[1], x[0])):
        declared = (nodes.get(label) or {}).get("properties") or {}
        props = {}
        for prop, c in sorted((st["properties_by_label"].get(label) or {}).items(), key=lambda x: (-x[1], x[0])):
            if prop == "evidence":
                continue
            if len(props) >= LABEL_PROPS:
                break
            d = {"n": c}
            units = (st["units_in_use"].get(label) or {}).get(prop)
            if units:
                d["units"] = sorted(units, key=lambda u: (-units[u], u))[:5]
            vals = (declared.get(prop) or {}).get("values") or ((declared.get(prop) or {}).get("items") or {}).get("values")
            if vals:
                d["values"] = list(vals)[:15]
            props[prop] = d
        labels[label] = {"count": n, "properties": props}
    links = [f"{p['source']} -{p['type']}-> {p['target']} ({p['count']})" for p in st["link_patterns"][:LINK_PATTERNS]]
    # the reactions by name, most linked first: a question names one, and a plan filters by the name the graph gives it
    linked: dict[str, int] = {}
    for e in loaded.doc.get("links") or []:
        if e.get("type") in ("ABOUT", "OF_REACTION") and (loaded.graph.nodes.get(e["target"]) or {}).get("label") == "Reaction":
            linked[e["target"]] = linked.get(e["target"], 0) + 1
    names = [str((loaded.graph.nodes[i].get("props") or {}).get("name") or "")[:120] for i in sorted(linked, key=lambda i: (-linked[i], i))]
    return {"graph_id": st.get("graph_id"), "labels": labels, "links": links,
            "reactions": list(dict.fromkeys(x for x in names if x))[:REACTIONS]}


def _plan_terms(plan: Any, out: set[str] | None = None) -> set[str]:
    """The labels and edge types a plan names."""
    out = set() if out is None else out
    if isinstance(plan, dict):
        for k, v in plan.items():
            if k in ("label", "to", "edge"):
                for x in v if isinstance(v, list) else [v]:
                    if isinstance(x, str):
                        out.add(x)
            else:
                _plan_terms(v, out)
    elif isinstance(plan, list):
        for x in plan:
            _plan_terms(x, out)
    return out


_NOT_PLAN = ("note", "use_case", "expect", "id", "description", "documents", "variants", "kind")


def _candidates(repo: Path, folder: Path | None) -> list[dict]:
    out = []
    for f in sorted((repo / "domain" / "competency").glob("*.yaml")):
        try:
            d = load_yaml(f) or {}
        except Exception:     # noqa: BLE001  (a file that does not read is no worked plan)
            continue
        if isinstance(d, dict) and isinstance(d.get("plan"), dict) and d.get("question"):
            out.append({"from": f"domain/competency/{f.name}", "question": d["question"], "plan": d["plan"]})
    if folder is not None:
        for sub in ("queries", "use-cases"):
            for f in sorted((folder / sub).glob("*.yaml")):
                try:
                    d = load_yaml(f) or {}
                except Exception:     # noqa: BLE001
                    continue
                if isinstance(d, dict) and isinstance(d.get("match"), dict) and d.get("question"):
                    out.append({"from": f"{sub}/{f.name}", "question": d["question"],
                                "plan": {k: v for k, v in d.items() if k not in _NOT_PLAN}})
    return out


def worked_plans(loaded: _Loaded, question: str, n: int = WORKED_PLANS) -> list[dict]:
    """The worked plans closest to the question: by the words their questions share with it (a set cosine), weighted
    by how much of what each plan names (labels, edge types) this graph holds; ties by file name."""
    have = {x["label"] for x in loaded.graph.nodes.values()} | {lk["type"] for lk in loaded.graph.links.values()}
    folder = Path(loaded.path) if loaded.path and Path(loaded.path).is_dir() else None
    q = _words(question)
    scored = []
    for c in _candidates(loaded.tk.repo, folder):
        w = _words(c["question"])
        terms = _plan_terms(c["plan"])
        fit = (len(terms & have) / len(terms)) if terms else 0.0
        sim = len(q & w) / math.sqrt(len(q) * len(w)) if q and w else 0.0
        score = round(sim * (0.25 + 0.75 * fit), 6)
        if score > 0:
            scored.append((-score, c["from"], c))
    scored.sort(key=lambda x: (x[0], x[1]))
    return [{"from": c["from"], "question": c["question"], "score": -s, "plan": c["plan"]} for s, _, c in scored[:n]]


def _root_label(plan: Any) -> str | None:
    """The label of the records a plan's answer is about (its root variable, or the first group key), if it names one."""
    if not isinstance(plan, dict) or not isinstance(plan.get("match"), dict):
        return None
    key = _root_key(plan)
    if key == plan["match"].get("as", "self"):
        lab = plan["match"].get("label")
    else:
        lab = next((st.get("to") for st in plan.get("steps") or [] if isinstance(st, dict) and st.get("as") == key), None)
    return lab if isinstance(lab, str) else None


# words of how a question is asked, not of what it is about: never searched by in the second route
_ASKING = {_w for _w in "test tested report reported use used measure measured study studied show shown find found give "
           "given list record recorded graph source paper literature data value known".split()}


def _stem(w: str) -> str:
    """A word without its plural or verb ending, so tested matches test and catalysts catalyst."""
    for end in ("ing", "es", "ed", "s"):
        if w.endswith(end) and len(w) - len(end) >= 4 and not w.endswith("ss"):
            return w[: -len(end)]
    return w


def second_route(loaded: _Loaded, question: str, plan: Any) -> dict:
    """Thorough's second retrieval route, in code: a keyword search over the whole graph's evidence for the question's
    distinctive terms (its words found in at most :data:`WIDE_COMMON` of the passages, else its common ones; the words
    no passage holds and the common ones are listed apart; none when a word is in no passage and none is distinctive), :data:`WIDE_K` passages, and the records its passages cite: all of them, and
    those of the plan's root label (a link's passage counts for its two ends), as ``scale graph retrieve``'s search
    route finds them."""
    from collections import Counter
    from .passages import tokens
    ix = loaded.index()
    df = getattr(ix, "_ask_df", None)
    if df is None:              # in how many passages each word occurs (by its stem), and its commonest form, once per index
        df, forms = Counter(), Counter()
        for it in ix.items:
            ws = tokens(str(it.get("text") or ""))
            forms.update(ws)
            df.update({_stem(w) for w in ws})
        form = {}
        for w, c in sorted(forms.items(), key=lambda x: (-x[1], x[0])):
            form.setdefault(_stem(w), w)
        df = ix._ask_df = {"df": df, "form": form}
    n = max(len(ix.items), 1)
    count, form = df["df"], df["form"]
    asked = [w for w in tokens(question) if w not in _STOP and w not in _ASKING and _stem(w) not in _ASKING and len(w) > 2]
    words = sorted({_stem(w) for w in asked})
    distinctive = [form[w] for w in words if 0 < count.get(w, 0) <= WIDE_COMMON * n]
    absent = sorted({w for w in asked if not count.get(_stem(w))})
    common = [form[w] for w in words if count.get(w, 0) > WIDE_COMMON * n]
    # no distinctive word: the common ones, ranked by BM25 all the same, unless a word of the question is in no passage
    # (the common ones alone would list records about something else)
    terms = " ".join(distinctive or ([] if absent else common))
    res = loaded.search(terms, k=WIDE_K, mode="keyword") if terms else {"hits": []}
    g = loaded.graph
    label = _root_label(plan)
    if label is not None and label not in (loaded.spec.get("nodes") or {}):
        label = None
    cited: list[str] = []
    of_label: list[str] = []
    for h in res["hits"]:
        for rec in [h.get("record")] + [a.get("record") for a in h.get("also") or []]:
            if not isinstance(rec, str):
                continue
            if rec not in cited:
                cited.append(rec)
            lk = g.links.get(rec)
            for c in ([lk["source"], lk["target"]] if lk else [rec] if rec in g.nodes else []):
                if label and c in g.nodes and g.is_a(c, label) and c not in of_label:
                    of_label.append(c)

    def named(rid: str) -> dict:
        rec = g.nodes.get(rid) or g.links.get(rid) or {}
        return {"record": rid, "label": rec.get("label") or rec.get("type"), "name": (rec.get("props") or {}).get("name")}
    return {"query": terms, "distinctive": bool(distinctive), "absent_terms": absent, "common_terms": common,
            "mode": "keyword", "k": WIDE_K,
            "hits": len(res["hits"]), "records": len(cited),
            "label": label, "of_label": len(of_label), "listed": [named(r) for r in (of_label or cited)[:WIDE_LISTED]]}


def _second_text(sec: dict) -> str:
    head = "A second route, a keyword search over the whole graph's evidence"
    apart = "".join([f"; no passage holds {', '.join(sec['absent_terms'])}" if sec["absent_terms"] else "",
                     f"; left out as common: {', '.join(sec['common_terms'])}"
                     if sec["common_terms"] and sec["distinctive"] else ""])
    if not sec["query"]:
        return (f"{head}, had no word of the question to search by: no passage holds "
                f"{', '.join(sec['absent_terms']) or 'any of them'}"
                + (f", and the others are common ({', '.join(sec['common_terms'])})" if sec["common_terms"] else "") + ".")
    found = (f"{sec['of_label']} of them records of {sec['label']}" if sec["label"] else "")
    listed = "; ".join(f"{x['record']} ({x['label']}{', ' + _cut(str(x['name']), 80) if x.get('name') else ''})"
                       for x in sec["listed"])
    what = "distinctive terms" if sec["distinctive"] else "words (none of them distinctive)"
    return (f"{head} for the question's {what} ({sec['query']!r}, k={sec['k']}{apart}), returned "
            f"{sec['hits']} passages citing {sec['records']} records" + (f", {found}" if found else "")
            + (f": {listed}" if listed else "") + ".")


def context(doc_or_path: Any, question: str, toolkit=None) -> dict:
    """The code-side context of a question (search hits, schema digest, worked plans), as :func:`ask` gives the model."""
    from .api import ScaleToolkit
    tk = toolkit or ScaleToolkit()
    loaded = _Loaded(tk, doc_or_path)
    return {"search": search_hits(loaded, question), "digest": schema_digest(loaded),
            "worked_plans": worked_plans(loaded, question)}


# ------------------------------------------------------------------------------------------------------------- helpers
def _cut(x: Any, n: int = TEXT_CHARS) -> Any:
    if isinstance(x, str) and len(x) > n:
        return x[: n - 1] + "…"
    return x


def _dump(x: Any) -> str:
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"), default=str)


def extract_json(text: str) -> Any:
    """The first JSON object of a model's reply: a ```json block, else the first object in the text."""
    if not isinstance(text, str):
        raise ScaleError("the model's reply is not text")
    for m in re.finditer(r"```(?:json)?\s*\n(.*?)```", text, re.S):
        try:
            v = json.loads(m.group(1))
            if isinstance(v, dict):
                return v
        except ValueError:
            pass
    dec = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch == "{":
            try:
                v, _ = dec.raw_decode(text[i:])
                if isinstance(v, dict):
                    return v
            except ValueError:
                continue
    raise ScaleError("the reply holds no JSON object")


def _digest_text(d: dict) -> str:
    lines = [f"Graph {d.get('graph_id')}. Labels (records) and their properties (records filling each; units; values):"]
    for label, x in d["labels"].items():
        parts = []
        for p, v in x["properties"].items():
            s = f"{p} {v['n']}"
            if v.get("units"):
                s += " [" + ", ".join(v["units"]) + "]"
            if v.get("values"):
                s += " {" + "|".join(map(str, v["values"])) + "}"
            parts.append(s)
        lines.append(f"- {label} ({x['count']}): " + "; ".join(parts))
    lines.append("Links (source -EDGE-> target (count)):")
    lines += [f"- {x}" for x in d["links"]]
    if d.get("reactions"):
        lines += ["Reactions by name (the most linked):", *(f"- {x}" for x in d["reactions"])]
    return "\n".join(lines)


def _plan_prompt(question: str, ctx: dict) -> str:
    worked = "\n\n".join(f"Q: {w['question']}\n```json\n{_dump(w['plan'])}\n```" for w in ctx["worked_plans"]) \
        or "(none)"
    hits = "\n".join(f"- {_dump(h)}" for h in ctx["search"]["hits"]) or "(none)"
    return (f"Question: {question}\n\n# This graph\n{_digest_text(ctx['digest'])}\n\n"
            f"# Evidence passages closest to the question (search: {ctx['search']['search']}; they show what the graph "
            f"holds, not the answer)\n{hits}\n\n# Worked plans for similar questions (on other graphs too: use only what "
            f"this graph holds)\n{worked}\n\nWrite the plan for the question.")


def _bound(b: Any) -> Any:
    if isinstance(b, dict) and b.get("record"):
        return f"{b['record']}#{b.get('path')}"
    return b


def _value(v: Any) -> Any:
    if isinstance(v, dict):
        return {k: _cut(x, VALUE_CHARS) for k, x in v.items() if k not in ("evidence_ids", "evidence")}
    if isinstance(v, list):
        return [_value(x) for x in v[:10]]
    return _cut(v, VALUE_CHARS)


def _source_of(loaded: _Loaded, row: dict) -> str:
    """The source a row is from: the one it binds, else that of its first evidence item."""
    for b in (row.get("bound") or {}).values():
        if isinstance(b, str) and (loaded.graph.nodes.get(b) or {}).get("label") == "Source":
            return b
    return next((str(e["source"]) for e in row.get("evidence") or [] if e.get("source")), "")


# How a text says that one thing changes with another, by the root of the word, and how a question asks for it. A row that
# only names a condition ("at elevated temperature and pressure") shares the question's words as much as one that says
# what the condition does; these tell the two apart.
_CHANGE = re.compile(r"\b(increas|decreas|rais|lower|higher|ris(?:e|es|ing)\b|fall|drop|reduc(?:es|ed by)\b|improv|enhanc|favou?r|unfavou?r|"
                     r"optim(?:um|al)|maxim|minim|var(?:y|ies)\b|affect|effect|influenc|depend|sensitiv|exceed|fast|slow|small|large|"
                     r"chang|shift|accelerat|suppress|promot|limit|less\b|more\b|greater|better|worse|too\b)", re.I)
_ASKS_CHANGE = re.compile(r"\b(effects?|affects?|influences?|impacts?|depends?|chang(?:e|es)|var(?:y|ies)|increases?|decreases?|raises?|"
                          r"lowers?|improves?|trends?|sensitive)\b", re.I)
_ASKS_COMPARISON = re.compile(r"\b(compar(?:e|es|ed|ison)|versus|vs|adding|better|differ|within each study)\b", re.I)
SERIES = 12                         # rows a source that varies what a comparison asks about gives before its next counts less
PROSE_WORDS = 6                     # a returned text of this many words says something: read once, it is known
SHARE = 0.3                         # each row a source has given makes its next one worth less: 1, 1/1.3, 1/1.6, …


WORDED_ROWS = 50000                 # the rows whose records' own words a text query is matched to
TEXT_SHARE = 0.4                    # of a text query's words, by weight, that a record's own words hold to match it
TEXT_BEST, TEXT_SOME = 200, 0.12    # and the best rows kept under it, with the least they hold: the query ranks, one rare
#                                     word of a list (sulfur, arsenic, phosphorus) never rules the others' records out


def _worded(loaded: _Loaded, text: dict, rows: list[dict], quoted: set[str]) -> list[dict]:
    """The rows a text query keeps: those whose quotes matched (``quoted``, by their bound ids) and those with a record
    of its ``vars`` whose own text, with the names of what it is about, holds at least :data:`TEXT_SHARE` of the query's
    words, or is among the :data:`TEXT_BEST` best where the rows hold most of its words; a rarer word weighs more, one that no row holds as the average."""
    from .passages import tokens
    ask = {_stem(w) for w in tokens(text["query"]) if w not in _STOP and w not in _ASKING and len(w) > 1}
    held: dict[str, set[str]] = {}

    def words(i: Any) -> set[str]:
        i = str(_bound(i)).split("#")[0]
        if i not in held:
            props = (loaded.graph.nodes.get(i) or {}).get("props") or {}
            about = [(loaded.graph.nodes.get(e["target"]) or {}).get("props") or {}
                     for e in (getattr(loaded.graph, "out", {}).get(i) or []) if e["type"] in ("ABOUT", "OF_REACTION")]
            said = [v for v in props.values() if isinstance(v, str)] + [str(p.get("name") or "") for p in about]
            held[i] = ask & {_stem(w) for v in said for w in tokens(v)}
        return held[i]
    has = []
    for r in rows:
        bound = r.get("bound") or {}
        has.append(set().union(*(words(bound[v]) for v in text.get("vars") or list(bound)[:1] if bound.get(v))))
    weight = {w: math.log(1 + len(rows) / c) for w in ask if (c := sum(w in h for h in has))}
    whole = sum(weight.values()) * len(ask) / max(len(weight), 1) or 1.0
    share = [round(sum(weight[w] for w in sorted(h)) / whole, 6) for h in has]
    known = 2 * len(weight) > len(ask)              # a query most of whose words no row holds is about something else
    best = set(sorted((i for i, s in enumerate(share) if known and s >= TEXT_SOME), key=lambda i: (-share[i], i))[:TEXT_BEST])
    return [r for i, r in enumerate(rows) if share[i] >= TEXT_SHARE or i in best or _dump(r.get("bound")) in quoted]


# What a test reports, by the name its source uses: one gives a conversion, the next a yield or a rate for the same thing.
OUTCOMES = ("conversion", "yield", "selectivity", "production_rate", "space_time_yield", "faradaic_efficiency",
            "current_density", "partial_current_density", "turnover_frequency", "results", "temperature", "pressure",
            "electrode_potential", "space_velocity")


def _with_outcomes(loaded: _Loaded, res: dict) -> dict:
    """The result with, for each test a row binds, the outcomes and conditions it reports that the plan did not return
    (:data:`OUTCOMES`): a plan that returns the conversion alone would show a source that reports yields as without any."""
    rows = []
    for r in res.get("rows") or []:
        more = {}
        for v, b in (r.get("bound") or {}).items():
            n = loaded.graph.nodes.get(b) if isinstance(b, str) else None
            if n and n.get("label") == "CatalyticTest":
                props = n.get("props") or {}
                more.update({f"{v}.{k}": props[k] for k in OUTCOMES if props.get(k) not in (None, [], {})
                             and f"{v}.{k}" not in (r.get("values") or {})
                             and not (isinstance(props[k], dict) and props[k].get("status") not in (None, "present"))})
        rows.append({**r, "values": {**(r.get("values") or {}), **more}} if more else r)
    return {**res, "rows": rows} if rows else res


def pick_rows(loaded: _Loaded, question: str, res: dict, n: int) -> tuple[dict, dict | None]:
    """The result with the ``n`` rows the answer writer reads first, and how they were picked (None when nothing was
    left out). A result comes in the graph's order, one source after another, so its first rows are often a few sources'
    only. Here the best row left is taken each time, a source's next row being worth less the more it has given
    (:data:`SHARE`), so that the sources share the rows and a close second row still comes before a remote first one. For
    a question about an effect, a row is better the more it speaks of change (:data:`_CHANGE`). A row is better the more
    of the returned properties it reports and the more of the question's words its values and quotes hold, a word
    counting for more the fewer of the rows hold it (one that every row holds, as the plan's own filters make them,
    tells nothing apart). A text of a record (a claim's statement, a quote) counts once: a plan that joins a claim to
    each of its source's tests returns the claim once per test, and the repeats say nothing new. Of equal rows, the one
    that adds most values its source has not shown yet, so that a source's series is seen; then the graph's order. The
    picked rows stay in the graph's order, a source's together. A comparison is read within a source: for a question
    that asks one, a source comes first when it has several catalysts and one holds the word of the question that tells
    the result's catalysts apart (copper with and without, or its amounts), the more of them the sooner,
    and gives its series (a quarter of the rows, at least :data:`SERIES`) before its next row counts for less; a test
    counts once, and a source still read in part is named (``series_cut``). This ranks closeness to the question, never how good a
    source is. A plan that orders its rows, and a grouped result, keep their own order."""
    from .passages import tokens
    rows = res.get("rows") or []
    if res.get("result_kind") == "groups" or len(rows) <= n:
        return res, None
    if (res.get("plan") or {}).get("order_by"):
        return res, {"shown": n, "of": len(rows), "by": "the plan's order"}

    def filled(v: Any) -> bool:
        return v not in (None, "", []) and not (isinstance(v, dict) and v.get("status") not in (None, "present")
                                                 and v.get("value") is None)
    def label(b: Any) -> Any:
        return (loaded.graph.nodes.get(b) or {}).get("label") if isinstance(b, str) else None
    asked = {_stem(w) for w in tokens(question) if w not in _STOP and w not in _ASKING and len(w) > 1}
    effect = bool(_ASKS_CHANGE.search(question))
    read: dict[str, tuple[frozenset, frozenset]] = {}

    def says(text: str) -> tuple[frozenset, frozenset]:       # the question's words and the words of change it holds
        if text not in read:
            read[text] = (frozenset(asked & {_stem(w) for w in tokens(text)}),
                          frozenset(m.lower() for m in _CHANGE.findall(text)) if effect else frozenset())
        return read[text]
    always, once, values, full = [], [], [], []               # each row's short values, and its texts by record
    for row in rows:
        vals, bound = row.get("values") or {}, row.get("bound") or {}
        texts = {}
        short = []
        for k, v in vals.items():
            d = _dump(v)
            if isinstance(v, str) and len(v.split()) >= PROSE_WORDS:
                texts[(str(_bound(bound.get(k.split(".")[0]))), d)] = says(d)
            else:
                short.append(says(d))
        for e in row.get("evidence") or []:
            if e.get("quote"):
                texts[(str(e.get("record") or e.get("source")), str(e["quote"]))] = says(str(e["quote"]))
        for b in bound.values():                      # a statement is also about the reactions and catalysts it is linked to
            if label(b) in ("Claim", "Hypothesis"):
                short += [says(str(((loaded.graph.nodes.get(e["target"]) or {}).get("props") or {}).get("name") or ""))
                          for e in getattr(loaded.graph, "out", {}).get(b) or [] if e["type"] == "ABOUT"]
        always.append((frozenset().union(*(w for w, _ in short)), frozenset().union(*(c for _, c in short))))
        once.append(texts)
        values.append({(k, _dump(v)) for k, v in vals.items() if filled(v)})
        full.append(min(1.0, len(values[-1]) / max(len(vals), 1)))
    words = [always[i][0].union(*(w for w, _ in once[i].values())) for i in range(len(rows))]
    held = {w: sum(w in ws for ws in words) for w in asked}
    weight = {w: math.log(len(rows) / c) for w, c in held.items() if c}
    most = sum(weight.values()) or 1.0
    # what a row is about: the test it binds, wherever the plan starts (from its reaction, all rows would share that one)
    about = [str(_bound(next((b for b in (r.get("bound") or {}).values() if label(b) == "CatalyticTest"),
                             next(iter((r.get("bound") or {}).values()), i)))) for i, r in enumerate(rows)]
    known: set[tuple[str, str]] = set()                       # the texts the picked rows hold
    tested: set[str] = set()                                  # the records the picked rows are about
    left: dict[str, list[int]] = {}
    source = [_source_of(loaded, row) for row in rows]
    for i, of in enumerate(source):
        left.setdefault(of, []).append(i)
    sources, source_rows = len(left), {s: tuple(of) for s, of in left.items()}
    seen: dict[str, set] = {s: set() for s in left}
    gave = dict.fromkeys(left, 0)

    def holds(cat: str) -> set[str]:               # the question's words a catalyst's name and components hold
        out = getattr(loaded.graph, "out", {}).get(cat) or []
        props = [(loaded.graph.nodes.get(i) or {}).get("props") or {}
                 for i in [cat, *(e["target"] for e in out if e["type"] == "HAS_COMPONENT")]]
        return asked & {_stem(w) for p in props for w in tokens(f"{p.get('name') or ''} {p.get('formula') or ''}")}
    # a comparison: the sources with two catalysts or more of which one holds a word of the question that tells the
    # result's catalysts apart (copper, not the zinc oxide that they all hold): with and without it, or its amounts
    apart: dict[str, int] = {}
    if _ASKS_COMPARISON.search(question):
        cats = {s: [holds(c) for c in sorted({b for i in of for b in (rows[i].get("bound") or {}).values()
                                              if label(b) == "Catalyst"})] for s, of in left.items()}
        every = [c for cs in cats.values() for c in cs]
        telling = {w for w in asked if 0 < sum(w in c for c in every) < 0.9 * len(every)}
        added = re.search(r"\badding (.+?) to\b", question, re.I)       # what is added tells them apart, not what it is added to
        telling = telling & {_stem(w) for w in tokens(added.group(1))} or telling if added else telling
        for s, cs in cats.items():                 # with it, and once more the weight where some are without it
            have = sum(bool(c & telling) for c in cs)
            apart[s] = 0 if len(cs) < 2 else min(have, 8) * (2 if 0 < have < len(cs) else 1)

    whole = max(SERIES, n // 4)                    # a series is read whole: the best of half a series is no finding
    series = any(apart.values())                   # then a row without the word matters as much, and a test counts once

    def score(i: int) -> float:
        new = [x for k, x in once[i].items() if k not in known]
        ws, cs = always[i][0].union(*(w for w, _ in new)), always[i][1].union(*(c for _, c in new))
        if series:
            return round(full[i] * (1.0 + 0.3 * sum(weight[w] for w in sorted(ws)) / most) * (0.1 if about[i] in tested else 1), 6)
        return round(full[i] * (0.05 + min(len(cs), 3) / 3
                                + (0.3 if effect else 1.0) * sum(weight[w] for w in sorted(ws)) / most), 6)

    def worth(s: str) -> float:
        return offer[s][0] * (1 + apart.get(s, 0) / 2) / (1 + SHARE * max(0, gave[s] - (whole - 1 if apart.get(s) else 0)))

    def best(s: str) -> tuple[float, int]:
        lack, _, i = min((-score(j), -len(values[j] - seen[s]), j) for j in left[s])
        return -lack, i
    offer = {s: best(s) for s in left}             # each source's best row left, and its score
    picked: list[int] = []
    while len(picked) < n:
        s = min(offer, key=lambda s: (-worth(s), gave[s], offer[s][1]))
        _, i = offer.pop(s)
        left[s].remove(i)
        seen[s] |= values[i]
        known.update(once[i])
        tested.add(about[i])
        gave[s] += 1
        picked.append(i)
        if left[s]:
            offer[s] = best(s)
    chosen = set(picked)

    def claims(of: Any) -> int:
        return len({b for i in of for b in (rows[i].get("bound") or {}).values() if label(b) == "Claim"})
    stated = claims(range(len(rows)))
    # a series is cut when a test of it is left out, not when a test's repeats are (a row for each of its components)
    read_of = {s: (len({about[i] for i in of if i in chosen}), len({about[i] for i in of})) for s, of in source_rows.items()}
    return ({**res, "rows": [rows[i] for i in sorted(chosen)] + [r for i, r in enumerate(rows) if i not in chosen]},
            {"shown": n, "of": len(rows), "by": "closeness to the question, shared among the sources",
             "sources_shown": len({source[i] for i in chosen}), "sources": sources,
             **({"series_cut": cut} if (cut := {s: f"{got} of {all_} rows" for s, (got, all_) in sorted(read_of.items())
                                                if apart.get(s) and 0 < got < all_}) else {}),
             **({"claims_shown": claims(chosen), "claims": stated} if stated else {})})


def _picked_text(p: dict) -> str:
    """How the writer's rows were picked, in words."""
    if "sources" not in p:
        return f"{p['shown']} of the {p['of']} rows, the first in {p['by']}"
    return (f"{p['shown']} of the {p['of']} rows, picked by code: those closest to the question, shared among "
            f"{p['sources_shown']} of the {p['sources']} sources"
            + (f"; they hold {p['claims_shown']} of the {p['claims']} different claims" if p.get("claims") else ""))


def compact_result(res: dict, rows: int = ROWS_SENT) -> dict:
    """What the answer writer reads: the result's status and counts, coverage and limitations, and its first rows (or
    groups) with their bound ids, values as reported and a few evidence items each."""
    cov = res.get("coverage") or {}
    out = {"status": res.get("status"), "result_kind": res.get("result_kind", "rows"),
           "row_count": res.get("row_count"), "returned": res.get("returned"),
           "access": (res.get("access") or {}).get("level"),
           "stages": [{k: s[k] for k in ("kind", "rows_in", "rows_out") if k in s} for s in cov.get("steps") or []],
           "left_out": (cov.get("excluded") or {}).get("by_reason") or {},
           "excluded": (cov.get("excluded") or {}).get("total", len(res.get("excluded") or [])),
           "missing_context": (cov.get("missing_context") or {}).get("total", len(res.get("missing_context") or [])),
           "limitations": res.get("limitations") or [],
           **({"search": res["search"]} if res.get("search") else {}),
           **({"schema_gaps": res["schema_gaps"]} if res.get("schema_gaps") else {})}
    if res.get("result_kind") == "groups":
        out["groups"] = [{k: _value(v) for k, v in g.items() if k != "rows"} for g in (res.get("groups") or [])[:rows]]
        out["shown"] = len(out["groups"])
    else:
        shown = []
        for r in (res.get("rows") or [])[:rows]:
            shown.append({"bound": {k: _bound(v) for k, v in (r.get("bound") or {}).items()},
                          "values": {k: _value(v) for k, v in (r.get("values") or {}).items() if v is not None},
                          "evidence": [{k: _cut(e.get(k)) for k in ("record", "source", "locator", "quote") if e.get(k)}
                                       for e in (r.get("evidence") or [])[:EVIDENCE_PER_ROW]]})
        out["rows"] = shown
        out["shown"] = len(shown)
    return out


def display_rows(loaded: _Loaded, res: dict, n: int = ROWS_SHOWN) -> dict:
    """The rows as a reader's table ("Data · N rows"): the plan's returned values as reported, and each row's first
    evidence item (its source's title and year, and the locator); with the record each row is about, so a page can
    select it. Groups show their keys and aggregates."""
    from .answering import short_title, shown_value
    nodes = loaded.graph.nodes

    def text(v: Any) -> str:
        if isinstance(v, dict):
            if v.get("record"):
                return str(((nodes.get(v["record"]) or {}).get("props") or {}).get("name") or v["record"])
            return shown_value(v)
        if isinstance(v, list):
            return "; ".join(text(x) for x in v[:10]) + (" …" if len(v) > 10 else "")
        return "" if v is None else str(v)

    def where(ev: dict | None) -> str:
        if not ev:
            return ""
        p = (nodes.get(ev.get("source")) or {}).get("props") or {}
        t = short_title(p.get("title") or p.get("name") or ev.get("source") or "", 48)
        return ", ".join(x for x in (t + (f" ({p['year']})" if p.get("year") else ""), ev.get("locator")) if x)
    if res.get("result_kind") == "groups":
        groups = res.get("groups") or []
        keys = list((groups[0].get("key") or {}).keys()) if groups else []
        aggs = [k for k in (groups[0] if groups else {}) if k not in ("key", "rows", "names")]
        rows = [[text((g.get("key") or {}).get(k)) for k in keys] + [text(g.get(a)) for a in aggs] for g in groups[:n]]
        recs = [next((v for v in (g.get("key") or {}).values() if isinstance(v, str) and v in nodes), None)
                for g in groups[:n]]
        return {"columns": keys + aggs, "rows": rows, "records": recs, "row_count": len(groups)}
    all_rows = res.get("rows") or []
    cols = list((all_rows[0].get("values") or {}).keys()) if all_rows else []
    root = None
    if all_rows:
        b = all_rows[0].get("bound") or {}
        root = next(iter(b), None)
    out, recs = [], []
    for r in all_rows[:n]:
        out.append([text((r.get("values") or {}).get(c)) for c in cols] + [where((r.get("evidence") or [None])[0])])
        b = (r.get("bound") or {}).get(root) if root else None
        recs.append((b.get("record") if isinstance(b, dict) else b) if b else None)
    return {"columns": cols + ["evidence"] if all_rows else [], "rows": out, "records": recs,
            "row_count": res.get("row_count") if isinstance(res.get("row_count"), int) else len(all_rows)}


def _returned(res: dict) -> list[str]:
    """The record ids a result returned (bound records, links and evidence owners of its rows, group keys): what an
    answer may cite as returned while it was written."""
    seen: set[str] = set()

    def add(x: Any) -> None:
        x = x.get("record") if isinstance(x, dict) else x
        if isinstance(x, str):
            seen.add(x.split("#")[0])
    for r in res.get("rows") or []:
        for b in (r.get("bound") or {}).values():
            add(b)
        for lk in r.get("links") or []:
            add(lk)
        for e in r.get("evidence") or []:
            add(e.get("record"))
    for g in res.get("groups") or []:
        for v in (g.get("key") or {}).values():
            add(v)
    return sorted(seen)


def _rows(res: dict) -> int:
    if res.get("result_kind") == "groups":
        return len(res.get("groups") or [])
    return len(res.get("rows") or [])


def _feedback(loaded: _Loaded, plan: Any, error: str | None, res: dict | None) -> str:
    """``scale graph explain``'s diagnostics of the plan, and the rows each stage kept, as the reviser reads them."""
    from . import grounding
    parts = []
    if error:
        parts.append(f"error: {error}")
    if isinstance(plan, dict):
        try:
            ex = grounding.explain(loaded.doc, loaded.spec, plan,
                                   evidence_index=loaded.index() if plan.get("text") else None)
        except ScaleError as e:
            ex = {"diagnostics": [{"level": "error", "where": "plan", "message": str(e)}]}
        for d in (ex.get("diagnostics") or [])[:20]:
            parts.append(f"{d.get('level')} at {d.get('where')}: {d.get('message')}"
                         + (f" (suggest: {_cut(_dump(d['suggest']), 400)})" if d.get("suggest") else ""))
        for s in (ex.get("stages") or [])[:20]:
            parts.append(f"stage {_dump(s)}")
    if res is not None:
        cov = res.get("coverage") or {}
        for s in cov.get("steps") or []:
            parts.append(f"ran {s.get('kind')}: {s.get('rows_in')} -> {s.get('rows_out')}")
        if res.get("schema_gaps"):
            parts.append("schema gaps: " + "; ".join(res["schema_gaps"]))
        if (cov.get("excluded") or {}).get("by_reason"):
            parts.append("left out: " + _dump(cov["excluded"]["by_reason"]))
    return "\n".join(parts) or "(no diagnostics)"


def _root_key(plan: dict) -> str:
    root = (plan.get("match") or {}).get("as", "self")
    gb = plan.get("group_by") or []
    if gb and root not in gb:
        return gb[0]
    return root


# --------------------------------------------------------------------------------------------------------- the client
def messages_client(model: str = DEFAULT_MODEL, *, max_tokens: int = 16000, effort: str | None = None,
                    client=None) -> Model:
    """The default model: one Messages API request per call, the key from the environment (``ANTHROPIC_API_KEY`` or
    the client library's own credentials; never logged). Needs the ``anthropic`` package (``pip install anthropic``);
    ``client`` is an existing client to reuse."""
    if client is None:
        try:
            import anthropic
        except ImportError:
            raise ScaleError("the default model client needs the anthropic package (pip install anthropic), and a key "
                             "in ANTHROPIC_API_KEY") from None
        client = anthropic.Anthropic()
    fallback = model.startswith(("claude-opus-5", "claude-fable-5", "claude-sonnet-5-5"))

    def call(messages: list[dict]) -> str:
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        msgs = [{"role": m["role"], "content": m["content"]} for m in messages if m["role"] != "system"]
        kw: dict[str, Any] = {"model": model, "max_tokens": max_tokens, "system": system, "messages": msgs}
        if effort:
            kw["output_config"] = {"effort": effort}
        if fallback:      # a declined request is re-run on the provider's fallback model inside the same call
            r = client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kw)
        else:
            r = client.messages.create(**kw)
        if getattr(r, "stop_reason", None) == "refusal":
            raise ScaleError("the model declined the request")
        return "".join(getattr(b, "text", "") for b in r.content if getattr(b, "type", None) == "text")
    call.model_id = model      # type: ignore[attr-defined]
    call.endpoint = DEFAULT_ENDPOINT      # type: ignore[attr-defined]
    return call


# ------------------------------------------------------------------------------------------------------------ the steps
# The loop as steps a caller drives with its own model (an explorer page calling the reader's provider, an agent): each
# step is code only and takes the model's last reply. ``prepare`` returns the first messages; ``run_plan`` and
# ``finish`` (or ``step``, which picks one by the state's stage) take the reply to those messages and return the next
# messages, or ``done`` with the result ``ask`` returns. The state is plain JSON, so it can cross a process or a web
# worker; the graph is given again at each step (a path is read once, through the toolkit's cache).
def _loaded(tk, doc_or_path: Any) -> _Loaded:
    return doc_or_path if isinstance(doc_or_path, _Loaded) else _Loaded(tk, doc_or_path)


def _kit(toolkit):
    if toolkit is not None:
        return toolkit
    from .api import ScaleToolkit
    return ScaleToolkit()


def _lap(state: dict, name: str, t: float) -> float:
    now = time.perf_counter()
    state["timings"][name] = round(state["timings"].get(name, 0.0) + now - t, 3)
    return now


def settings(depth: Any = DEFAULT_DEPTH, max_revisions: Any = None) -> dict:
    """The numbers a depth stands for (:data:`DEPTHS`), with ``max_revisions`` overriding its revisions when given."""
    if depth == "deep":
        raise ScaleError("depth deep is the query-graph skill's tool loop, not this fixed loop: answer with the "
                         "query-graph skill (skills/query-graph/SKILL.md), or in the graph explorer with the slider at Deep")
    if depth not in DEPTHS:
        raise ScaleError(f"depth is one of {', '.join(DEPTHS)}, not {depth!r}")
    out = dict(DEPTHS[depth])
    if max_revisions is not None:
        if isinstance(max_revisions, bool) or not isinstance(max_revisions, int) or not 0 <= max_revisions <= 5:
            raise ScaleError("max_revisions is a whole number from 0 to 5")
        out["max_revisions"] = max_revisions
    return out


def _check_args(question: Any, depth: Any = DEFAULT_DEPTH, max_revisions: Any = None) -> dict:
    if not isinstance(question, str) or not question.strip():
        raise ScaleError("ask a question")
    return settings(depth, max_revisions)


def prepare(doc_or_path: Any, question: str, *, depth: str = DEFAULT_DEPTH, max_revisions: int | None = None,
            toolkit=None) -> dict:
    """Step 1, code only: the question's context (search hits, schema digest, worked plans, as many as ``depth`` gives)
    and the plan prompt. Returns ``{"state", "messages"}``: send ``messages`` to the model and give its reply to
    :func:`run_plan`. The depth and its numbers are kept in the state, which every later step reads."""
    conf = _check_args(question, depth, max_revisions)
    t = time.perf_counter()
    state: dict[str, Any] = {"stage": "plan", "question": question, "depth": depth, "settings": conf,
                             "max_revisions": conf["max_revisions"], "timings": {}, "model_calls": 0, "second": None}
    loaded = _loaded(_kit(toolkit), doc_or_path)
    t = _lap(state, "load", t)
    ctx = {"search": search_hits(loaded, question, conf["k"]), "digest": schema_digest(loaded),
           "worked_plans": worked_plans(loaded, question, conf["worked_plans"])}
    state["context"] = {"search": ctx["search"]["search"], "search_hits": len(ctx["search"]["hits"]),
                        "worked_plans": [w["from"] for w in ctx["worked_plans"]]}
    state["conv"] = [{"role": "system", "content": PLAN_SYSTEM}, {"role": "user", "content": _plan_prompt(question, ctx)}]
    state.update(attempts=[], plan=None, tried=None, ran=None)
    _lap(state, "context", t)
    return {"state": state, "messages": state["conv"]}


def _expect(state: Any, stage: str) -> dict:
    if not isinstance(state, dict) or state.get("stage") != stage:
        have = state.get("stage") if isinstance(state, dict) else None
        raise ScaleError(f"this step takes a state at stage {stage!r}, not {have!r}")
    return copy.deepcopy(state)


def run_plan(doc_or_path: Any, state: dict, reply: str, *, toolkit=None) -> dict:
    """Step 2, code only: read the plan in the model's ``reply`` and run it on the graph. Returns the revision prompt
    (with ``scale graph explain``'s feedback) while revisions are left and the plan failed or returned no rows; the
    answer prompt when it returned rows; else ``done`` with the result (an absence written by code, or unanswered)."""
    state = _expect(state, "plan")
    t = time.perf_counter()
    loaded = _loaded(_kit(toolkit), doc_or_path)
    t = _lap(state, "load", t)
    state["model_calls"] += 1
    state["conv"].append({"role": "assistant", "content": reply})
    attempts, plan, question = state["attempts"], state["plan"], state["question"]
    res, error, new, kept = None, None, None, False
    try:
        new = extract_json(reply)
    except ScaleError as e:
        error = f"{e}: write the plan as one JSON object"
    if new is not None:
        new.setdefault("question", question)
        new.setdefault("evidence", True)
        if isinstance(new.get("match"), dict) and isinstance(new["match"].get("text"), dict):    # written one level down
            new.setdefault("text", new["match"].pop("text"))
        for s in new.get("steps") or [] if isinstance(new.get("steps"), list) else []:
            if isinstance(s, dict) and isinstance(s.get("to"), list):      # one of several labels: any label, as the engine reads it
                s.pop("to")
        if not new.get("group_by"):
            new.setdefault("limit", PLAN_LIMIT)
        if attempts and new == plan and state["ran"] is not None:      # the same plan again: its empty result stands
            attempts.append({"plan": new, "status": state["ran"]["status"], "rows": state["ran"]["rows"], "kept": True})
            kept = True
        else:
            state["tried"] = new
            try:
                res = loaded.run(copy.deepcopy(new))
                if (not new.get("group_by") and not new.get("order_by") and (res.get("row_count") or 0) > _rows(res)
                        and state["settings"]["rows"] < new["limit"] < PLAN_LIMIT):
                    new["limit"] = PLAN_LIMIT      # a cut in the graph's order loses whole sources: pick from them all
                    res = loaded.run(copy.deepcopy(new))
            except ScaleError as e:
                error = str(e)
            except (KeyError, TypeError, ValueError) as e:        # a plan of a shape the executor cannot read
                error = f"the plan cannot be read: {type(e).__name__} {e}"
            if res is not None:                # a plan ran: its result is the answer's (a later plan that failed is listed)
                state["plan"] = new
                state["ran"] = {"status": res.get("status"), "rows": _rows(res), "row_count": res.get("row_count"),
                                "access": res.get("access"), "records": _returned(res),
                                "display": display_rows(loaded, res),
                                **({"ran_as": res["ran_as"]} if res.get("ran_as") else {}),    # a text query's, by ids
                                "result": {k: v for k, v in compact_result(res, 0).items()
                                           if k not in ("rows", "groups", "shown")}}
    t = _lap(state, "run", t)
    if not kept:
        att: dict[str, Any] = {"plan": new, "status": "error" if error else res.get("status"),
                               "rows": 0 if error else _rows(res)}
        if error:
            att["error"] = error
        attempts.append(att)
        if not error and not _rows(res) and state["settings"]["second_route"] and state["second"] is None:
            state["second"] = second_route(loaded, question, new)      # thorough: once, before any absence
            t = _lap(state, "second_route", t)
        if (error or not _rows(res)) and len(attempts) <= state["max_revisions"]:
            fb = _feedback(loaded, new, error, None if error else res)
            if not error and state["second"] is not None:
                fb += "\n" + _second_text(state["second"])
            att["feedback"] = fb
            _lap(state, "explain", t)
            what = "could not be run" if error else f"returned no rows (status {res.get('status')})"
            state["conv"].append({"role": "user", "content": REVISE.format(what=what, feedback=fb)})
            return {"state": state, "messages": state["conv"]}
    ran = state["ran"]
    if ran is None:                                 # no plan ran: said so, nothing filled
        from . import answering
        lead = ("No query plan written for the question ran on this graph, so it is not answered here. "
                f"The last error: {attempts[-1].get('error') if attempts else 'none'}.")
        cited = {"form": "unanswered", "lead": {"text": lead, "cites": []}, "points": [], "own": [],
                 "limits": {"counts": None, "line": "", "text": "",
                            "full": answering.ABSENCE_REMINDER[0].upper() + answering.ABSENCE_REMINDER[1:] + "."},
                 "sources": []}
        return _done(state, "unanswered", cited, None, None)
    if not ran["rows"]:                             # an absence: written by code, in the wording the routes allow
        from . import answering
        plan = state["plan"]
        if state["settings"]["second_route"] and state["second"] is None:   # a kept plan's empty result, unrun here
            state["second"] = second_route(loaded, question, plan)
        sec = state["second"]
        label = _root_label(plan)
        lead = (f"Not found by these routes: the query plan matched no {label + ' ' if label else ''}record of this graph "
                f"that answers the question as asked (status {ran['status']}), and the evidence search for the question "
                f"(search: {state['context']['search']}) gave the plan writer the passages closest to it.")
        if sec is not None and sec["query"]:
            lead += (f" Thorough's second route, a keyword search over the whole graph's evidence for {sec['query']!r}, "
                     + ("found passages citing records the plan did not return; they are listed under How it was "
                        "answered." if sec["of_label"] else "found no record of that label the plan did not return."))
        routes = [{"name": "plan", "plan": plan, "key": _root_key(plan)}]
        if sec is not None and sec["label"] and sec["query"]:       # the second route checks the plan's recall; the answer is the plan's
            routes.append({"name": "search", "search": {"query": sec["query"], "k": sec["k"], "mode": "keyword"},
                           "label": sec["label"], "checks": "plan"})
        claims = [{"kind": "absence", "wording": "not_found", "says": lead,
                   "retrieve": {"routes": routes, "combine": "plan", "intent": {"answer_kind": "absence"}}}]
        limits = "A differently worded question may find records these routes did not."
        rendered = answering.render_answer(loaded.doc, claims, lead, limits, spec=loaded.spec, search=loaded.search,
                                           graph=loaded.graph, evidence_index=loaded.index(), style="cited",
                                           result=ran["result"])
        _lap(state, "check", t)
        return _done(state, "absence", rendered["cited"], {"lead": lead, "claims": claims, "limits": limits},
                     rendered.get("check"))
    n = state["settings"]["rows"]
    res = _with_outcomes(loaded, res)
    chosen, picked = pick_rows(loaded, question, res, n)       # the answer, from the returned rows only
    shown = compact_result(chosen, n)
    if picked and picked.get("series_cut"):         # a source read in part, by its id: the writer names no best of it
        shown = {"series_cut": picked["series_cut"], **shown}
    state["ran"]["picked"] = picked
    if picked:                                      # the reader's table opens with the rows the answer was written from
        state["ran"]["display"] = display_rows(loaded, chosen)
    state["stage"], state["repaired"] = "answer", False
    state["answer_conv"] = [
        {"role": "system", "content": ANSWER_SYSTEM},
        {"role": "user", "content": f"Question: {question}\n\nThe plan that ran:\n```json\n{_dump(state['plan'])}\n```\n\n"
                                    f"Its result ({_picked_text(picked) if picked else str(shown['shown']) + ' of ' + str(_rows(res)) + ' ' + shown['result_kind']}):\n```json\n{_dump(shown)}\n```"}]
    return {"state": state, "messages": state["answer_conv"]}


def _own_path(loaded: _Loaded, c: Any) -> Any:
    """A value claim as a row gives it, read as meant: its path without the plan's variable ("test.conversion"), its value without
    the fields that are not the value (a curator's note, a qualifier)."""
    from .answering import IDENTITY_FIELDS, VALUE_FIELDS
    if isinstance(c, dict) and isinstance(c.get("value"), list) and len(c["value"]) == 1:
        c = {**c, "value": c["value"][0]}
    if isinstance(c, dict) and c.get("kind") == "value" and isinstance(c.get("value"), dict):    # copied whole from a row:
        c = {**c, "value": {k: v for k, v in c["value"].items() if k in VALUE_FIELDS or k in IDENTITY_FIELDS}}
    if isinstance(c, dict) and c.get("kind") == "value" and isinstance(c.get("path"), str) and "." in c["path"]:
        props = (loaded.graph.nodes.get(str(c.get("record")).split("#")[0]) or {}).get("props") or {}
        first, rest = c["path"].split(".", 1)
        if first not in props and rest.split(".")[0].split("[")[0] in props:
            c = {**c, "path": rest}
    if isinstance(c, dict) and c.get("kind") == "value" and isinstance(c.get("value"), dict):    # one entry of a list, unnamed
        had = ((loaded.graph.nodes.get(str(c.get("record")).split("#")[0]) or {}).get("props") or {}).get(c.get("path"))
        if isinstance(had, list):
            same = [i for i, x in enumerate(had) if isinstance(x, dict) and all(x.get(k) == v for k, v in c["value"].items())]
            if len(same) == 1:
                c = {**c, "path": f"{c['path']}.{same[0]}"}
    return c


def _counts(ran: dict) -> set[float]:
    """The numbers of the result itself, that an answer's Limits may state: its rows, its sources and those shown."""
    found = [v for d in (ran.get("picked") or {}, ran.get("result") or {}, ran) for v in d.values()]
    return {float(v) for v in found if isinstance(v, (int, float)) and not isinstance(v, bool)}


def finish(doc_or_path: Any, state: dict, reply: str, *, toolkit=None) -> dict:
    """Step 3, code only: render the answer's typed claims in the model's ``reply`` and check them against the graph.
    Returns ``done`` with the result, or, once, the repair prompt listing the check's failures."""
    from . import answering
    state = _expect(state, "answer")
    t = time.perf_counter()
    loaded = _loaded(_kit(toolkit), doc_or_path)
    t = _lap(state, "load", t)
    state["model_calls"] += 1
    state["answer_conv"].append({"role": "assistant", "content": reply})
    plan = state["plan"]
    spec, rendered, check, failures = None, None, None, []
    try:
        spec = extract_json(reply)
        claims = spec.get("claims")
        if not isinstance(claims, list) or not claims or not isinstance(spec.get("lead"), str):
            raise ScaleError("the answer is {lead, claims (a non-empty list), limits}")
        claims = [({**c, "plan": plan} if isinstance(c, dict) and c.get("kind") == "count"
                   and c.get("plan") in (None, "final") else c) for c in claims]
        claims = [_own_path(loaded, c) for c in claims]
        spec["claims"] = claims
        ran_as = state["ran"].get("ran_as")        # a count is checked on the plan as it ran
        checked = [{**c, "plan": ran_as} if ran_as and isinstance(c, dict) and c.get("kind") == "count" and c.get("plan") == plan
                   else c for c in claims]
        rendered = answering.render_answer(loaded.doc, checked, spec["lead"], spec.get("limits"), spec=loaded.spec,
                                           search=loaded.search, graph=loaded.graph, evidence_index=loaded.index(),
                                           style="cited", result=state["ran"]["result"],
                                           lead_claims=spec.get("lead_claims"), counts=_counts(state["ran"]))
        check = rendered.get("check")
        if not (check and check.get("passes")):
            failures = [f"claim {f['index']} ({f['kind']}): {'; '.join(f.get('reasons') or [])}"
                        for f in (check or {}).get("failures") or []]
            for k_, v in ((check or {}).get("own_words") or {}).items():
                if v:
                    failures.append(f"{k_.replace('_', ' ')} in the lead or limits: {_dump(v)}")
    except ScaleError as e:
        failures = [str(e)]
    _lap(state, "check", t)
    passes = bool(check and check.get("passes"))
    if not passes and not state["repaired"]:       # at most one repair
        state["repaired"] = True
        state["answer_conv"].append({"role": "user", "content": REPAIR.format(failures="\n".join(f"- {x}" for x in failures))})
        return {"state": state, "messages": state["answer_conv"]}
    cited = rendered["cited"] if rendered else {
        "form": "answer", "lead": {"text": "The answer could not be written from its claims.", "cites": []},
        "points": [], "own": [], "sources": [],
        "limits": {"counts": answering.limits_counts(state["ran"]["result"]),
                   "line": answering.limits_line(answering.limits_counts(state["ran"]["result"])), "text": "",
                   "full": answering.limits_line(answering.limits_counts(state["ran"]["result"]))
                   + "; " + answering.ABSENCE_REMINDER + "."}}
    if not passes:
        cited["warning"] = "The code check of this answer did not pass: read its claims against the rows before using it."
    return _done(state, "answered", cited, spec, check)


def step(doc_or_path: Any, state: dict, reply: str, *, toolkit=None) -> dict:
    """The next step for the state's stage: :func:`run_plan` for a plan, :func:`finish` for an answer."""
    stage = state.get("stage") if isinstance(state, dict) else None
    if stage == "plan":
        return run_plan(doc_or_path, state, reply, toolkit=toolkit)
    if stage == "answer":
        return finish(doc_or_path, state, reply, toolkit=toolkit)
    raise ScaleError(f"no step follows a state at stage {stage!r}: start with prepare")


def _how(state: dict) -> dict:
    """What "How it was answered" shows: the depth, the model calls, every plan tried, the plan that ran, the evidence
    search and thorough's second route."""
    ran = state["ran"]
    return {"depth": state["depth"], "model_calls": state["model_calls"], "max_model_calls": 2 + state["max_revisions"] + 1,
            "attempts": [{"n": i + 1, **{k: a[k] for k in ("plan", "status", "rows", "error", "kept") if k in a}}
                         for i, a in enumerate(state["attempts"])],
            "plan": state["plan"] if ran else state["tried"],
            "ran": {k: ran[k] for k in ("status", "rows", "row_count")} if ran else None,
            "read": _picked_text(ran["picked"]) if ran and ran.get("picked") else None,
            "search": {"route": state["context"]["search"], "hits": state["context"]["search_hits"]},
            "second": (_second_text(state["second"]) + (" The plan did not return them: read them before taking this as "
                                                       "an absence." if state["second"]["of_label"] else ""))
            if state["second"] is not None else None}


def _done(state: dict, kind: str, cited: dict, spec: Any, check: Any) -> dict:
    from .answering import cited_markdown
    ran = state["ran"]
    cited = {**cited, "rows": ran["display"] if ran and ran["rows"] else None, "how": _how(state)}
    answer = cited_markdown(cited)
    if cited.get("warning"):
        answer = f"> {cited['warning']}\n\n" + answer
    out: dict[str, Any] = {"question": state["question"], "depth": state["depth"],
                           "plan": state["plan"] if ran else state["tried"],
                           "attempts": state["attempts"], "search": state["context"]["search"],
                           "context": {"search_hits": state["context"]["search_hits"],
                                       "worked_plans": state["context"]["worked_plans"]}}
    if ran:
        out["result"] = ran["result"]
    if state["second"] is not None:
        out["second_route"] = state["second"]
    out.update(answer_kind=kind, answer=answer, cited=cited, spec=spec, check=check, model_calls=state["model_calls"],
               max_model_calls=2 + state["max_revisions"] + 1, timings=dict(state["timings"]),
               access=ran["access"] if ran else None, records=ran["records"] if ran else [])
    state["stage"] = "done"
    return {"state": state, "done": True, "result": out}


# ------------------------------------------------------------------------------------------------------------- the loop
def ask(doc_or_path: Any, question: str, model: Model | str | None = None, *, depth: str = DEFAULT_DEPTH,
        max_revisions: int | None = None, toolkit=None, egress=None) -> dict:
    """Answer ``question`` from one graph (a document, a file or a folder of parts) in a fixed loop (module docstring):
    :func:`prepare`, then :func:`step` with each reply of ``model`` until done. ``model`` is a callable ``messages ->
    text``, or a model id for :func:`messages_client` (the command line's convenience; nothing else needs a model
    package). ``depth`` is ``fast`` or ``thorough`` (:data:`DEPTHS`); ``max_revisions`` overrides its revisions. ``egress`` (default: the model's endpoint and the policy from the environment or the graph's data
    repository) is checked before any model call, and so is the toolkit's own gate."""
    from .egress import EgressGate
    _check_args(question, depth, max_revisions)
    t0 = time.perf_counter()
    tk = _kit(toolkit)
    loaded = _Loaded(tk, doc_or_path)
    endpoint = getattr(model, "endpoint", None) or (DEFAULT_ENDPOINT if not callable(model) else None)
    # before anything leaves for a model: the gate of the model's own endpoint (the default client's, else
    # $SCALE_EGRESS_ENDPOINT), and the toolkit's, whose caller receives the answer
    for gate in [egress or EgressGate.from_env(endpoint)] + ([tk.egress] if tk.egress is not None else []):
        gate.check(loaded.doc, "the graph asked about", loaded.where)
    if model is None or isinstance(model, str):
        model = messages_client(model or DEFAULT_MODEL)
    load = time.perf_counter() - t0
    r = prepare(loaded, question, depth=depth, max_revisions=max_revisions, toolkit=tk)
    spent = 0.0
    while not r.get("done"):
        s = time.perf_counter()
        reply = model(r["messages"])
        spent += time.perf_counter() - s
        r = step(loaded, r["state"], reply, toolkit=tk)
    out = r["result"]
    timings = out["timings"]
    timings["load"] = round(timings.get("load", 0.0) + load, 3)
    timings["model"] = round(spent, 3)
    timings["total"] = round(time.perf_counter() - t0, 3)
    return out


__all__ = ["ask", "prepare", "run_plan", "finish", "step", "context", "messages_client", "compact_result",
           "extract_json", "schema_digest", "search_hits", "worked_plans", "second_route", "settings", "pick_rows", "DEFAULT_MODEL",
           "DEPTHS", "DEFAULT_DEPTH"]
