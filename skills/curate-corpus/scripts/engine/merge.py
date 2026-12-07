#!/usr/bin/env python3
"""Merge figure fragments into a scale-catal graph (deterministic).

    merge.py <graph.json> <frag.json>... -o <out.json>

A fragment: {"job": "<job>", "nodes": [...], "links": [...], "patches": [{"node": "<existing id>",
"evidence": [items], "append": {"<list prop>": [items]}, "set": {"<prop>": value}}]}.
New node/link ids must contain "/<job>/"; evidence ids added by patches must start with "<job>-"; value ids must be new within their list.
Prints a JSON summary; exits 1 on any conflict.
"""
import argparse
import json
import sys


KEEP_FIRST = False
CORROBORATED = []  # duplicate value ids whose readings agree within 2 x combined uncertainty


def merge(graph, frags, conflicts=None):
    conflicts = [] if conflicts is None else conflicts
    corroborated = CORROBORATED
    nodes = {n["id"]: n for n in graph["nodes"]}
    link_ids = {x["id"] for x in graph["links"]}
    problems, set_by, counts = [], {}, {}
    for path, f in frags:
        job = f.get("job") or ""
        c = counts.setdefault(job or path, {"nodes": 0, "links": 0, "patches": 0, "values": 0})
        if not job:
            problems.append(f"{path}: no job")
            continue
        for n in f.get("nodes") or []:
            if f"/{job}/" not in n.get("id", ""):
                problems.append(f"{job}: node id {n.get('id')} lacks /{job}/")
            if n.get("id") in nodes or n.get("id") in link_ids:
                problems.append(f"{job}: duplicate id {n.get('id')}")
                continue
            nodes[n["id"]] = n
            graph["nodes"].append(n)
            c["nodes"] += 1
        for x in f.get("links") or []:
            if f"/{job}/" not in x.get("id", ""):
                problems.append(f"{job}: link id {x.get('id')} lacks /{job}/")
            if x.get("id") in link_ids or x.get("id") in nodes:
                problems.append(f"{job}: duplicate id {x.get('id')}")
                continue
            for end in ("source", "target"):
                if x.get(end) not in nodes:
                    problems.append(f"{job}: link {x['id']} {end} {x.get(end)} not a node")
            link_ids.add(x["id"])
            graph["links"].append(x)
            c["links"] += 1
        for p in f.get("patches") or []:
            n = nodes.get(p.get("node"))
            if n is None:
                problems.append(f"{job}: patch on unknown node {p.get('node')}")
                continue
            props = n.setdefault("props", {})
            c["patches"] += 1
            have = {e.get("id") for e in props.get("evidence") or []}
            for e in p.get("evidence") or []:
                if not str(e.get("id", "")).startswith(f"{job}-") or e["id"] in have:
                    problems.append(f"{job}: evidence id {e.get('id')} must start {job}- and be new")
                    continue
                props.setdefault("evidence", []).append(e)
                have.add(e["id"])
            for k, items in (p.get("append") or {}).items():
                cur = props.get(k)
                if cur is not None and not isinstance(cur, list):
                    problems.append(f"{job}: {p['node']}.{k} is not a list")
                    continue
                have_v = {x.get("id"): x for x in (cur or []) if isinstance(x, dict)}
                keep = []
                for it in items:
                    if isinstance(it, dict) and it.get("id") in have_v:
                        first = have_v[it["id"]]
                        a_, b_ = first.get("value"), it.get("value")
                        if isinstance(a_, (int, float)) and isinstance(b_, (int, float)) and first.get("unit") == it.get("unit"):
                            tol = 2 * ((first.get("uncertainty") or 0) ** 2 + (it.get("uncertainty") or 0) ** 2) ** 0.5
                            if abs(a_ - b_) <= max(tol, 1e-9):  # an independent reading that agrees: corroboration
                                first.setdefault("evidence_ids", []).extend(
                                    e for e in it.get("evidence_ids") or [] if e not in first["evidence_ids"])
                                corroborated.append({"node": p["node"], "id": it["id"], "values": [a_, b_],
                                                     "from": job})
                                continue
                        msg = (f"{job}: value id {it['id']} already in {p['node']}.{k} "
                               f"(kept {first.get('value')} {first.get('unit')}, dropped {it.get('value')} {it.get('unit')})")
                        if KEEP_FIRST:
                            conflicts.append({"node": p["node"], "prop": k, "id": it["id"], "kept": first,
                                              "dropped": it, "dropped_from": job})
                        else:
                            problems.append(msg)
                        continue
                    if isinstance(it, dict):
                        have_v[it.get("id")] = it
                    keep.append(it)
                props.setdefault(k, []).extend(keep)
                c["values"] += len(keep)
            for k, v in (p.get("set") or {}).items():
                key = (p["node"], k)
                if key in set_by:
                    problems.append(f"{job}: {p['node']}.{k} also set by {set_by[key]}")
                    continue
                old = props.get(k)
                if isinstance(old, dict) and old.get("status") == "present":
                    problems.append(f"{job}: {p['node']}.{k} already present in the text graph; append evidence instead")
                    continue
                set_by[key] = job
                props[k] = v
                c["values"] += 1
    return graph, problems, counts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("graph")
    ap.add_argument("frags", nargs="*")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--keep-first", action="store_true",
                    help="a value id two fragments give: keep the first, drop the later, list it in --conflicts")
    ap.add_argument("--conflicts", help="write the dropped duplicates here (JSON) for a gap")
    a = ap.parse_args()
    global KEEP_FIRST
    KEEP_FIRST = a.keep_first
    conflicts = []
    g = json.load(open(a.graph))
    frags = [(p, json.load(open(p))) for p in a.frags]
    g, problems, counts = merge(g, frags, conflicts)
    if a.conflicts:
        json.dump(conflicts, open(a.conflicts, 'w'), indent=1)
    json.dump(g, open(a.out, "w"), indent=1, ensure_ascii=False)
    print(json.dumps({"out": a.out, "fragments": counts, "problems": problems[:40], "n_problems": len(problems),
                      "conflicts": len(conflicts), "corroborated": len(CORROBORATED)}))
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
