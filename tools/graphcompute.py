"""Graph computations on a scale-catal document with GRAPH (``graph-runtime-sci``, pinned to exactly
:data:`PINNED`; docs/querying.md, "Graph computations").

A query plan (:mod:`pgraph_query`) reads records and their values; a graph computation reads only the shape of the
graph: which records are linked, by which link types, through which paths, components, dominators, flows or rankings.
SCALE builds an immutable GRAPH projection of a document and runs one GRAPH request on it:

* **The projection.** One node per record, ``{id, types}``: its label and the label's ancestors in the schema the
  document pins (``is_a``, at any depth). One edge per link, ``{id, source, target, relation}``: its link type. The
  schema's hierarchies go with it: each label's ``is_a`` as GRAPH's type hierarchy (a type constraint on Sample
  matches a CatalystSample) and each link type's ``specializes`` as its relation hierarchy (a scope on EXAMINES follows
  USES_CATALYST, OF_REACTION and CHARACTERIZES). A link whose ends are not both records of the document is left out
  and counted (``projection.left_out``); nothing else is.
* **Bindings.** The projection is bound to the document's sha256 as a query result names it
  (:func:`passages.graph_sha256`), the schema version it pins with that version's spec digest
  (:func:`pgraph.spec_sha256`), its access (:func:`pgraph_query.document_access`) and the view it was computed on, so
  its identity changes with any of them.
* **Access.** With a ``viewer`` (institution, person or project ids; ``[]`` for the public) the computation runs on
  the view :func:`pgraph.filter_for` makes for that viewer on the day embargoes are read (``scale graph filter``): a
  record the viewer may not see is not in the projection, so no witness, count or ranking can name it. Without one it
  runs on the whole document, and the result, like a query's, goes only where the whole document may go (its
  ``access``).
* **The result.** GRAPH's result as its contract writes it (``graph``: status, the normalized request, the answer,
  limitations and a reproducible ``result_id``), checked against the projection's records (``verified``: the
  problems ``verify_result`` finds, empty when the answer checks out), and ``witnesses``: every record the answer
  names, mapped back to the document (its id, label or link type, name, a link's ends and its evidence items:
  source, locator, kind and the quote as the document holds it). An operation GRAPH does not provide is its
  ``unsupported`` result, with GRAPH's message.

Everything is deterministic: the same document, schema, view, operation and parameters give the same result,
``result_id`` included (timings are left out). :class:`Prepared` holds what a computation reuses; a caller keeps it
per document digest (``ScaleToolkit`` keeps it with a loaded document while its file is unchanged).
"""

from __future__ import annotations

from typing import Any, NamedTuple

from . import pgraph
from .util import ScaleError

DISTRIBUTION = "graph-runtime-sci"
PINNED = "0.2.0"                         # the exact version pyproject.toml pins: a new one is a deliberate change
EVIDENCE_FIELDS = ("id", "source", "locator", "kind", "evidence_type", "quote", "note")
SUMMARY_WITNESSES = 20


def runtime():
    """The ``graph_runtime`` module, refused unless it is the pinned version (an installation that resolved another
    version computes under a contract SCALE has not been checked against)."""
    try:
        import graph_runtime
    except ImportError as exc:
        raise ScaleError(f"graph computations need {DISTRIBUTION}=={PINNED} (a dependency of scale-catal); it is not "
                         "installed here") from exc
    if graph_runtime.__version__ != PINNED:
        raise ScaleError(f"{DISTRIBUTION} {graph_runtime.__version__} is installed; SCALE is pinned to {PINNED} "
                         "(pyproject.toml): install that version")
    return graph_runtime


def operations() -> list[str]:
    """The operations of the pinned GRAPH contract."""
    return list(runtime().OPERATIONS)


def _ancestors(spec: dict, label: str) -> list[str]:
    """A label's ancestors in the schema, nearest first: the spec's ``ancestors`` when it states them, else its
    ``is_a`` chain (a label the schema does not declare has none)."""
    decl = (spec.get("nodes") or {}).get(label)
    if not isinstance(decl, dict):
        return []
    if isinstance(decl.get("ancestors"), list):
        return [a for a in decl["ancestors"] if isinstance(a, str) and a != label]
    out, seen = [], {label}
    up = decl.get("is_a")
    while isinstance(up, str) and up not in seen:
        out.append(up)
        seen.add(up)
        up = ((spec.get("nodes") or {}).get(up) or {}).get("is_a")
    return out


def hierarchies(spec: dict) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """GRAPH's type and relation hierarchies from the schema: each label's ``is_a`` (``{label: [parent]}``) and each
    link type's ``specializes`` (``{link type: [the link type it narrows]}``), where the schema states them."""
    def parents(v: Any) -> list[str]:
        vs = v if isinstance(v, list) else [v]
        return sorted({x for x in vs if isinstance(x, str) and x})
    types = {lab: parents(d.get("is_a")) for lab, d in sorted((spec.get("nodes") or {}).items())
             if isinstance(d, dict) and parents(d.get("is_a"))}
    relations = {e: parents(d.get("specializes")) for e, d in sorted((spec.get("edges") or {}).items())
                 if isinstance(d, dict) and parents(d.get("specializes"))}
    return types, relations


class Prepared(NamedTuple):
    """What a computation on one document, schema and view reuses."""
    projection: Any                      # graph_runtime.Projection
    doc: dict                            # the document computed on (the viewer's view, or the whole document)
    nodes: list[dict]                    # the records it was built from, as Projection.build takes them
    edges: list[dict]
    type_parents: dict
    relation_parents: dict
    access: dict                         # pgraph_query.document_access of ``doc``
    left_out: dict                       # links left out, by reason
    view: str                            # "the whole document", or the viewer and the day


def _viewer(viewer: Any) -> list[str] | None:
    if viewer is None:
        return None
    if not isinstance(viewer, list) or not all(isinstance(v, str) and v for v in viewer):
        raise ScaleError("viewer is a list of institution, person or project ids ([] for the public)")
    return sorted(set(viewer))


def prepare(doc: dict, spec: dict, viewer: list[str] | None = None, date: str | None = None,
            digest: str | None = None) -> Prepared:
    """The GRAPH projection of ``doc`` under ``spec``: the whole document, or (``viewer``) the view
    :func:`pgraph.filter_for` makes for that viewer, embargoes read on ``date`` or today, whichever is earlier.
    ``digest``: the document's :func:`passages.graph_sha256` when the caller holds it."""
    from .passages import graph_sha256
    from .pgraph_query import document_access
    gr = runtime()
    if not isinstance(doc, dict) or not isinstance(doc.get("nodes"), list) or not isinstance(doc.get("links"), list):
        raise ScaleError("not a scale-catal document (node-link JSON with nodes and links)")
    viewer = _viewer(viewer)
    day = pgraph.embargo_day(date, pgraph.embargo_today(), "date")
    if viewer is None:
        work, view = doc, "the whole document"
    else:
        work = pgraph.filter_for(doc, viewer, day)
        view = f"viewer {', '.join(viewer) or 'public'} on {day}"
    nodes, ids = [], set()
    for n in work["nodes"]:
        nid, label = n.get("id"), n.get("label")
        if not isinstance(nid, str) or not nid or nid in ids:
            raise ScaleError(f"the document has a node whose id is missing or used twice ({nid!r}): validate it first")
        ids.add(nid)
        types = [label, *_ancestors(spec, label)] if isinstance(label, str) and label else []
        nodes.append({"id": nid, "types": types})
    edges, left, eids = [], {}, set()
    for e in work["links"]:
        eid, rel = e.get("id"), e.get("type")
        if not isinstance(eid, str) or not eid or eid in eids or not isinstance(rel, str) or not rel:
            raise ScaleError(f"the document has a link whose id or type is missing, or whose id is used twice ({eid!r}): "
                             "validate it first")
        eids.add(eid)
        if e.get("source") not in ids or e.get("target") not in ids:
            left["link_end_not_a_record"] = left.get("link_end_not_a_record", 0) + 1
            continue
        edges.append({"id": eid, "source": e["source"], "target": e["target"], "relation": rel})
    tp, rp = hierarchies(spec)
    access = document_access(work, day)
    bindings = {"graph_sha256": digest or graph_sha256(doc), "schema": "scale-catal",
                "schema_version": str(spec.get("version")), "spec_sha256": pgraph.spec_sha256(spec),
                "access": access["level"], "view": view}
    try:
        # the schema's whole vocabulary is declared, with any extension label or link type the records use: a
        # request may name a type or link type no record of this view has (an empty, complete answer), and what the
        # view leaves out cannot be told from what the schema declares
        p = gr.Projection.build(nodes=nodes, edges=edges, bindings=bindings, type_parents=tp, relation_parents=rp,
                                node_types=sorted(set(spec.get("nodes") or {}) | {t for n in nodes for t in n["types"]}
                                                  | {x for k, v in tp.items() for x in (k, *v)}),
                                relations=sorted(set(spec.get("edges") or {}) | {e["relation"] for e in edges}
                                                 | {x for k, v in rp.items() for x in (k, *v)}))
    except gr.ProjectionError as exc:
        raise ScaleError(f"the document cannot be projected for GRAPH: {exc}") from exc
    return Prepared(p, work, nodes, edges, tp, rp, access, left, view)


def _named(x: Any, into: set[str]) -> None:
    if isinstance(x, str):
        into.add(x)
    elif isinstance(x, dict):
        for k, v in x.items():              # a map keyed by node id (scores, ranks) names its keys
            if isinstance(k, str):
                into.add(k)
            _named(v, into)
    elif isinstance(x, list):
        for v in x:
            _named(v, into)


def _evidence(props: dict) -> list[dict]:
    ev = props.get("evidence") if isinstance(props, dict) else None
    return [{k: it[k] for k in EVIDENCE_FIELDS if k in it} for it in ev if isinstance(it, dict)] \
        if isinstance(ev, list) else []


def witnesses(prep: Prepared, answer: Any) -> list[dict]:
    """Every record of the projection the answer names (a node or link id anywhere in it), mapped back to the
    document: ``{id, record: node|link, label or type, name, (source, target,) evidence}``, sorted by id. Only the
    records of the projection are looked up: a record outside the view is never named."""
    names: set[str] = set()
    _named(answer, names)
    p = prep.projection
    nodes = {n["id"]: n for n in prep.doc["nodes"]}
    links = {e["id"]: e for e in prep.doc["links"]}
    out = []
    for rid in sorted(names):
        if p.has_node(rid):
            n = nodes[rid]
            props = n.get("props") if isinstance(n.get("props"), dict) else {}
            out.append({"id": rid, "record": "node", "label": n.get("label"), "name": props.get("name"),
                        "evidence": _evidence(props)})
        if p.has_edge(rid):
            e = links[rid]
            props = e.get("props") if isinstance(e.get("props"), dict) else {}
            out.append({"id": rid, "record": "link", "type": e.get("type"), "name": props.get("name"),
                        "source": e["source"], "target": e["target"], "evidence": _evidence(props)})
    return out


def compute(prep: Prepared, operation: str, params: dict | None = None) -> dict:
    """Run one GRAPH request (``operation`` with ``params``, as GRAPH's contract names them: sources, targets, scope,
    costs, limits, ...) on a prepared projection. Never raises for a request GRAPH refuses: its result says so."""
    gr = runtime()
    if not isinstance(operation, str) or not operation:
        raise ScaleError(f"op is the name of a GRAPH operation ({', '.join(gr.OPERATIONS)})")
    params = {} if params is None else params
    if not isinstance(params, dict):
        raise ScaleError("params is a JSON object of the operation's parameters (sources, targets, scope, ...)")
    clash = sorted(k for k in ("operation", "projection") if k in params)
    if clash:
        raise ScaleError(f"params must not set {clash}: op names the operation, and the projection is the document's")
    p = prep.projection
    res = gr.execute(p, {**params, "operation": operation, "projection": p.identity})
    data = res.to_dict(timing=False)
    ok = data["status"] in (gr.COMPLETED, gr.INTERRUPTED)
    problems = gr.verify_result(res, nodes=prep.nodes, edges=prep.edges, type_parents=prep.type_parents,
                                relation_parents=prep.relation_parents) if ok else []
    wit = witnesses(prep, data.get("answer")) if ok else []
    limits = ["Graph computations read the links between records, never their values: a path, a component or a "
              "ranking says how records are connected in this document, not what the sources report about them."]
    if prep.left_out:
        limits.append(f"Links left out of the projection: {prep.left_out}.")
    if prep.access["level"] != "public":
        limits.append(f"Access {prep.access['level']}: the result, every witness, count and ranking, may go only "
                      "where the document computed on may go; for a public result give viewer [] (the view "
                      "`scale graph filter --public` makes).")
    return {"status": data["status"], "operation": operation, "graph": data, "verified": problems,
            "witnesses": wit, "access": prep.access, "view": prep.view,
            "projection": {"identity": p.identity, "bindings": dict(p.bindings), "nodes": p.node_count,
                           "links": p.edge_count, "relations_used": sorted({e["relation"] for e in prep.edges}), "left_out": dict(prep.left_out),
                           "runtime": f"{DISTRIBUTION} {PINNED}", "contract": gr.CONTRACT},
            "limitations": limits}


def summary(res: dict) -> dict:
    """A short read of a result: its status, GRAPH's error, the answer's top-level fields, the first witnesses (no
    evidence) and the limitations."""
    g = res["graph"]
    ans = g.get("answer")
    top = {k: v for k, v in ans.items() if not isinstance(v, (dict, list))} if isinstance(ans, dict) else None
    wit = [{k: w[k] for k in ("id", "record", "label", "type", "name") if w.get(k) is not None}
           for w in res["witnesses"][:SUMMARY_WITNESSES]]
    return {"status": res["status"], "operation": res["operation"], "error": g.get("error"), "answer": top,
            "witnesses": {"count": len(res["witnesses"]), "first": wit}, "verified": res["verified"],
            "access": res["access"]["level"], "view": res["view"], "result_id": g.get("result_id"),
            "limitations": list(g.get("limitations") or []) + res["limitations"],
            "more": "format json: the whole result, with the evidence of every witness"}
