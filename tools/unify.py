"""Copies of one thing kept by several sources, made one shared record: a graph kept as parts, on demand.

A source curated on its own may name the things every source names (carbon monoxide, hydrogen, argon) under its own
id (``<ns>/<slug>/species/co``). Such a record is that source's alone, so the graph holds one copy per source and the
sources do not meet through it: a question about CO finds each paper apart. ``plan`` finds the copies that are the
same thing and makes each group one shared record (``<ns>/species/<name>``, or the shared record the graph holds
already), every reference following, every source's evidence kept on it. Nothing else changes.

Two records are one only when nothing tells them apart, strictest first:

* **An identifier** of one kind (InChI, InChIKey, SMILES, CAS) that both state and that is the same; one that both
  state and that differs keeps them apart.
* Otherwise **the same formula**, exactly (CO is not Co), and **names that agree**: the same name (case, spacing and
  punctuation aside), or a name that is the formula itself. The same formula under two other names (ethanol and
  dimethyl ether) is not merged: it is listed for a person.
* With no formula, **the same name**, and no formula or identifier on either.
* And always: the same charge, species kind, elemental composition and isotopic label wherever either states one (a
  13C-labelled CO is not CO), and no property that belongs to the source's own reagent (``properties`` such as a
  concentration or a purity, a ``scope``); such a record stays the source's, listed.

A merged record keeps the values its members agree on (one member's bookkeeping: ``note``, ``origin``; the others'
listed), and the evidence of every member, each item with its source. Links follow; two links of one source that
become the same (same ends, type and content besides the evidence) become one with both evidence items. The parts
are written again (``graphparts.split``), and the graph must validate, or nothing is returned. Deterministic. It
changes ids, so a person reviews the report before ``--write``.
"""

from __future__ import annotations

import copy
import re
from collections import defaultdict
from pathlib import Path

from . import graphparts, pgraph
from .util import ScaleError, dump_canonical

LABELS = ("ChemicalSpecies",)
IDENTIFYING = ("inchi", "inchikey", "smiles", "cas")
MUST_AGREE = ("charge", "species_kind", "elemental_composition", "isotopic_label")     # the formula: its own rule
OWN = ("properties", "scope")                        # the source's own reagent, not the species
BOOKKEEPING = frozenset({"evidence", "origin", "note", "as_reported", "description", "unmodeled", "generality",
                         "object_kind", "status", "name"})


_MINUS = str.maketrans({"\u2212": "-", "\u2013": "-", "\u2014": "-", "\u207a": "+", "\u207b": "-"})


def _norm_name(v) -> str:
    """A name compared: case, spacing and punctuation aside, but not ``*`` (adsorbed: *CO is not CO), ``+`` or ``-``
    (a typographic minus read as ``-``)."""
    return re.sub(r"[^a-z0-9+\-*]+", "", str(v or "").translate(_MINUS).lower())


def _names(v) -> set[str]:
    """The names a printed name gives: itself, and around a parenthesis each part ("C2H4 (ethylene)", "Ar (control
    atmosphere)" names C2H4 and ethylene, Ar)."""
    s = re.sub(r"\s*\(ads\)", "", str(v or ""), flags=re.I)        # *CO(ads) names *CO
    out = {_norm_name(s)}
    m = re.fullmatch(r"\s*(.*?)\s*\((.*)\)\s*", s)
    if m:
        out |= {_norm_name(m.group(1)), _norm_name(m.group(2))}
    return out - {""}


_EL = re.compile(r"([A-Z][a-z]?)(\d*)")


def _composition(f: str | None) -> dict | None:
    """The element counts of a plain formula (C2H5OH and C2H6O agree), or None for one this does not read (a
    leading isotope number such as 13CO2, a hydrate dot, an adsorbed ``*``): those compare as written."""
    if not f or not re.fullmatch(r"[A-Za-z0-9()]+[+-]*\d*[+-]*", f) or f[0].isdigit():
        return None
    body = re.sub(r"[+-]\d*$|\d*[+-]+$", "", f)

    def read(t: str) -> dict | None:
        out: dict[str, int] = {}
        i = 0
        while i < len(t):
            if t[i] == "(":
                depth, j = 1, i + 1
                while j < len(t) and depth:
                    depth += {"(": 1, ")": -1}.get(t[j], 0)
                    j += 1
                if depth:
                    return None
                inner = read(t[i + 1:j - 1])
                m = re.match(r"\d*", t[j:])
                n = int(m.group(0) or 1)
                if inner is None:
                    return None
                for k, v in inner.items():
                    out[k] = out.get(k, 0) + v * n
                i = j + len(m.group(0))
                continue
            m = _EL.match(t, i)
            if not m or not m.group(0):
                return None
            out[m.group(1)] = out.get(m.group(1), 0) + int(m.group(2) or 1)
            i = m.end()
        return out
    return read(body)


def _ids(p: dict) -> dict[str, str]:
    out = {k: re.sub(r"\s+", "", str(p[k])).lower() for k in IDENTIFYING if isinstance(p.get(k), str) and p[k]}
    for k, v in sorted((p.get("identifiers") or {}).items()):
        if v and k.lower() in IDENTIFYING:
            out[k.lower()] = re.sub(r"\s+", "", str(v)).lower()
    return out


def _formula(p: dict) -> str | None:
    f = p.get("formula")
    return re.sub(r"\s+", "", f.translate(_MINUS)) if isinstance(f, str) and f.strip() else None


def _adsorbed(p: dict) -> bool:
    """A species named adsorbed (``*CO``, ``CO(ads)``, "adsorbed CO"): never one with its free form."""
    n = str(p.get("name") or "")
    return "*" in n or bool(re.search(r"\(ads\)|\bads\b|adsorbed", n, re.I))


def _why_apart(a: dict, b: dict) -> str | None:
    """Why record ``a`` is not the thing ``b`` is (None: it is). ``b`` may be a group so far: its values combined and
    every member's name (``_names``)."""
    pa, pb = a.get("props") or {}, b.get("props") or {}
    if _adsorbed(pa) != _adsorbed(pb):
        return "adsorbed on one only"
    for p in (pa, pb):
        for k in OWN:
            if p.get(k) not in (None, "", {}, []):
                return f"states its own {k}"
    ia, ib = _ids(pa), _ids(pb)
    if any(k in ib and ib[k] != v for k, v in ia.items()):
        return "identifiers differ"
    same_id = any(k in ib and ib[k] == v for k, v in ia.items())
    for k in MUST_AGREE:
        if k == "isotopic_label":
            if pa.get(k) != pb.get(k):
                return "isotopic labels differ"
        elif k in pa and k in pb and dump_canonical(pa[k]) != dump_canonical(pb[k]):
            return f"{k} differs"
    if same_id:
        return None
    fa, fb = _formula(pa), _formula(pb)
    na, nb = _names(pa.get("name")), b.get("_names") or _names(pb.get("name"))
    # the names agree: one name in common, or a name that is the other's formula (or its own)
    agree = bool(na & nb) or bool(fa and _norm_name(fa) in nb) or bool(fb and _norm_name(fb) in na)
    if fa and fb:
        if fa == fb:
            return None if agree or _norm_name(fa) in na or _norm_name(fb) in nb else "same formula, other names"
        ca, cb = _composition(fa), _composition(fb)
        if ca and ca == cb and agree:                   # one compound written two ways (C2H5OH, C2H6O), one name
            return None
        return "formulas differ"
    if (ia or ib) and not (fa or fb):
        return "an identifier on one only"
    return None if agree else "names differ"


def _group(members: list[dict]) -> dict:
    """A group so far, as one record to compare with: the values its members state (the first member's where they
    differ in bookkeeping; they never differ in what must agree) and every member's name."""
    props: dict = {}
    for m in members:
        for k, v in (m.get("props") or {}).items():
            props.setdefault(k, v)
    return {"id": members[0]["id"], "props": props,
            "_names": set().union(*(_names((m.get("props") or {}).get("name")) for m in members))}


def _slug(v: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(v).lower()).strip("-") or "species"


def _evidence_ids(v, ids: dict[str, str]):
    """``v`` with the evidence ids its values cite (``evidence_ids``) renamed by ``ids``."""
    if isinstance(v, list):
        return [_evidence_ids(x, ids) for x in v]
    if isinstance(v, dict):
        return {k: ([ids.get(x, x) for x in x_] if k == "evidence_ids" and isinstance(x_, list) else _evidence_ids(x_, ids))
                for k, x_ in v.items()}
    return v


def _merge_props(members: list[dict]) -> tuple[dict, list[dict]]:
    """The merged record's props, and the bookkeeping values left out (listed). Each member's evidence items join
    the record; an item whose id another member's item already has takes another (``e1-2``), and the values of
    that member citing it follow."""
    head = copy.deepcopy(members[0].get("props") or {})
    left = []
    ev = list(head.get("evidence") or [])
    used = {e.get("id") for e in ev if isinstance(e, dict) and e.get("id")}
    for m in members[1:]:
        p = m.get("props") or {}
        ren = {}
        for e in p.get("evidence") or []:
            eid = e.get("id") if isinstance(e, dict) else None
            if eid and eid in used:
                ren[eid] = next(f"{eid}-{k}" for k in range(2, 10_000) if f"{eid}-{k}" not in used)
            if eid:
                used.add(ren.get(eid, eid))
        p = _evidence_ids(p, ren) if ren else p
        for e in p.get("evidence") or []:
            e = {**e, "id": ren[e["id"]]} if isinstance(e, dict) and e.get("id") in ren else e
            if e not in ev:
                ev.append(e)
        for k, v in p.items():
            if k == "evidence":
                continue
            if k not in head:
                head[k] = copy.deepcopy(v)
            elif dump_canonical(head[k]) != dump_canonical(v) and k in BOOKKEEPING:
                left.append({"record": m["id"], "property": k, "value": v})
    if ev:
        head["evidence"] = ev
    return head, left


def _link_key(lk: dict) -> tuple:
    said = {k: v for k, v in (lk.get("props") or {}).items() if k != "evidence"}
    return (lk.get("source"), lk.get("type"), lk.get("target"), dump_canonical(said))


def plan(folder: str | Path, repo, labels: tuple[str, ...] = LABELS) -> dict:
    """The report of making each group of copies one shared record in the parts folder ``folder``, and the files
    that would change: ``{"report": ..., "files": {relative path: text}}``."""
    from .commons import _rename
    folder = Path(folder)
    parts = graphparts.read_parts(folder)
    doc = graphparts.build(parts)
    gid = (doc.get("graph") or {}).get("graph_id") or ""
    if "/graph/" in gid:
        ns = gid.split("/graph/", 1)[0]
    elif gid.endswith("/graph"):
        ns = gid[: -len("/graph")]
    else:
        raise ScaleError(f"{folder}: the header names no graph_id <ns>/graph[/<name>], so its namespace is unknown")
    sids = {n["id"]: n["id"].split("/source/", 1)[1] for n in doc["nodes"] if n.get("label") == "Source" and "/source/" in n["id"]}
    owner = graphparts._owner_fn(sids)
    taken = {r["id"] for r in doc["nodes"] + doc["links"]}
    groups, apart = [], defaultdict(list)
    for label in labels:
        # records with a formula first, so a record named only ("NaOH") finds the group its name is the formula of
        recs = sorted((n for n in doc["nodes"] if n.get("label") == label),
                      key=lambda n: (_formula(n.get("props") or {}) is None, owner(n["id"]) is not None, n["id"]))
        by_name: dict[str, list[list[dict]]] = defaultdict(list)   # a group's names and formula -> the group

        def register(c: list[dict], n: dict) -> None:
            pn = n.get("props") or {}
            for k in _names(pn.get("name")) | ({_norm_name(_formula(pn))} if _formula(pn) else set()):
                if c not in by_name[k]:
                    by_name[k].append(c)
        clusters: list[list[dict]] = []
        bucket: dict[str, list[list[dict]]] = defaultdict(list)   # candidates only: the same formula, else the same name
        for n in recs:
            pn = n.get("props") or {}
            f = _formula(pn)
            comp = _composition(f)
            key = f"c:{dump_canonical(comp)}" if comp else f"f:{f}" if f else f"n:{_norm_name(pn.get('name'))}"
            # a record with no formula meets every group one of its names names (a "CO" named only, a "DMSO")
            if f:
                cands = list(bucket[key])
            else:
                cands = []
                for k in sorted(_names(pn.get("name"))):
                    cands += [c for c in by_name[k] if c not in cands]
            home = None
            for c in cands:
                why = _why_apart(n, _group(c))
                if why is None:
                    home = c
                    break
                # a near miss worth a person's look: the same formula or the same name, kept apart for a reason
                pc = c[0].get("props") or {}
                if (_formula(pn) and _formula(pn) == _formula(pc)) or (_names(pn.get("name")) & _names(pc.get("name"))):
                    apart[(label, c[0]["id"])].append({"record": n["id"], "why": why})
            if home is not None:
                home.append(n)
            else:
                home = [n]
                clusters.append(home)
                bucket[key].append(home)
            register(home, n)
        for c in clusters:
            owned = [m for m in c if owner(m["id"])]
            if len(c) < 2 or not owned:                 # one record, or shared records only: nothing to make one
                continue
            shared = [m for m in c if not owner(m["id"])]
            clean = [m for m in shared if re.fullmatch(re.escape(ns) + r"/[a-z]+/[^/]+", m["id"])]
            if clean:
                keep = clean[0]["id"]
            else:
                p = c[0].get("props") or {}
                base = f"{ns}/{label.lower().removeprefix('chemical')}/{_slug(p.get('name') or p.get('formula'))}"
                keep = base if base not in taken else next(f"{base}-{k}" for k in range(2, 10_000) if f"{base}-{k}" not in taken)
                taken.add(keep)
            first = clean[0] if clean else c[0]
            ordered = [first] + [m for m in c if m is not first]
            props, left = _merge_props(ordered)
            groups.append({"label": label, "id": keep, "name": props.get("name"), "formula": props.get("formula"),
                           "members": [m["id"] for m in c], "sources": len({owner(m["id"]) for m in owned}),
                           "props": props, "left_out": left})
    ids = {m: g["id"] for g in groups for m in g["members"] if m != g["id"]}
    merged = {g["id"]: g for g in groups}
    out = _rename(copy.deepcopy(doc), ids)
    nodes, seen = [], set()
    for n in out["nodes"]:
        if n["id"] in merged:
            if n["id"] in seen:
                continue
            seen.add(n["id"])
            n = {**n, "props": merged[n["id"]]["props"]}
        nodes.append(n)
    links, keys, folded = [], {}, 0
    for lk in out["links"]:                          # two links of one source that became the same are one
        k = (owner(lk["id"]),) + (_link_key(lk)[:3] if lk.get("type") == "REPORTED_IN" else _link_key(lk))
        if k in keys:
            held = keys[k].setdefault("props", {}).setdefault("evidence", [])
            held.extend(e for e in (lk.get("props") or {}).get("evidence") or [] if e not in held)
            folded += 1
            continue
        keys[k] = lk
        links.append(lk)
    out = {**out, "nodes": nodes, "links": links}
    new_parts = graphparts.split(out)
    bad = graphparts.problems(new_parts)
    if bad:
        raise ScaleError("the parts would not build: " + "; ".join(bad[:5]))
    built = graphparts.build(new_parts)
    spec = pgraph.load_spec(pgraph.spec_for(repo, (built.get("graph") or {}).get("schema_version"), None, built))
    val = pgraph.validate(built, spec)
    files = {}
    old = {"parts/header.json": parts["header"], "parts/shared.json": parts["shared"],
           **{f"parts/sources/{s}.json": p for s, p in parts["sources"].items()}}
    new = {"parts/header.json": new_parts["header"], "parts/shared.json": graphparts._sorted(new_parts["shared"]),
           **{f"parts/sources/{s}.json": graphparts._sorted(p) for s, p in new_parts["sources"].items()}}
    for rel, part in new.items():
        if rel not in old or dump_canonical(graphparts._sorted(old[rel]) if rel != "parts/header.json" else old[rel]) != dump_canonical(part):
            files[rel] = dump_canonical(part)
    before = {lab: sum(1 for n in doc["nodes"] if n.get("label") == lab) for lab in labels}
    after = {lab: sum(1 for n in built["nodes"] if n.get("label") == lab) for lab in labels}
    report = {"folder": str(folder), "labels": list(labels), "records_before": before, "records_after": after,
              "groups": [{k: v for k, v in g.items() if k != "props"} for g in sorted(groups, key=lambda g: (-len(g["members"]), g["id"]))],
              "kept_apart": [{"label": lab, "near": first, "records": recs} for (lab, first), recs in sorted(apart.items())],
              "links_folded": folded, "ids_changed": len(ids),
              "validation": {"errors": len(val.errors), "warnings": len(val.warnings), "error_examples": val.errors[:10]}}
    return {"report": report, "files": files}


def write(result: dict, folder: str | Path) -> list[str]:
    folder = Path(folder)
    for rel, text in result["files"].items():
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_text(text, encoding="utf-8")
    return sorted(result["files"])


def render(r: dict) -> str:
    o = [f"# Copies made one shared record in {r['folder']}", ""]
    for lab in r["labels"]:
        o.append(f"- {lab}: {r['records_before'][lab]} records before, {r['records_after'][lab]} after.")
    o += [f"- {len(r['groups'])} groups made one; {r['ids_changed']} ids changed; {r['links_folded']} links that became "
          f"the same folded into one.", f"- Validation: **{r['validation']['errors']} errors**, {r['validation']['warnings']} warnings.",
          "", "## Made one", "", "| shared record | name | formula | copies | sources |", "|---|---|---|---|---|"]
    o += [f"| {g['id']} | {g['name']} | {g.get('formula') or ''} | {len(g['members'])} | {g['sources']} |" for g in r["groups"]]
    if r["kept_apart"]:
        o += ["", "## Kept apart (for a person: the same formula or name, but something tells them apart)", ""]
        for k in r["kept_apart"][:200]:
            o.append(f"- near {k['near']}: " + "; ".join(f"{x['record']} ({x['why']})" for x in k["records"][:8]))
    left = [x for g in r["groups"] for x in g["left_out"]]
    if left:
        o += ["", f"## Bookkeeping values of the copies not kept ({len(left)}; the merged record keeps one)", ""]
        o += [f"- {x['record']}: {x['property']} = {str(x['value'])[:100]}" for x in left[:100]]
    if r["validation"]["error_examples"]:
        o += ["", "## Validation errors", ""] + [f"- {e.get('record')}: {e.get('message')}" for e in r["validation"]["error_examples"]]
    return "\n".join(o) + "\n"
