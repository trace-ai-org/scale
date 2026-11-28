"""Several scale-catal graphs into one graph kept as parts: brought to one schema version, merged where they can be.

Graphs curated apart (by different people, under different schema versions, with different scopes) are joined
source by source, with the same rules a one-source contribution follows (``commons.contribute``):

1. **One version.** The target's version is the folder's (an existing parts folder such as graphs/catal-commons) or,
   for a new folder, ``version`` (default: the highest version the inputs pin that the tools hold). An input pinning
   an older version is upgraded to it first with ``upgrade.plan``, the report the upgrade-curation skill reads, ids
   kept; an input whose upgrade stops, or that pins a newer version than the target, is left out and reported (moving
   the target is a person's decision: ``scale graph upgrade``).
2. **Source by source.** Each input is split into its sources (``graphparts.split``) and each source, with the shared
   records it reaches and only its own evidence on them (``graphparts.subset``), is folded into the target: its ids
   move into the target's namespace, its quotes are capped under the target's rights, and a shared record the target
   holds already (the same id, or the same identity: label and identifier, InChI, SMILES, ORCID or ROR, else name with
   no conflicting formula) is merged, never duplicated. A value that differs from the one held is not written: it is
   a conflict for the reviewer.
3. **Sources once.** A source the target (or an earlier input) holds already, by DOI, identifier, text digest, or title
   and year, is not added again: the first curation wins, in the order the inputs are given, and the others are
   listed with what matched.
4. **Checked.** The target must build and validate after every source, with every quote within the cap; nothing is
   written otherwise. A new folder starts from the first input (upgraded and capped), in its namespace.

Nothing is merged across sources by guesswork: two records of two curations are one only through the identity rules
above. ``harmonize`` returns the report and the files; ``write`` writes them. Deterministic.
"""

from __future__ import annotations

import re
import shutil
import tempfile
from pathlib import Path

from . import commons, graphparts, pgraph, rights
from .util import ScaleError, dump_canonical, dump_yaml, load_doc

# A source with no rights entry is taken as in copyright: no quote of it is kept (as a contribution from a reader's
# browser is). The person gives the real entry (--rights) to keep the quotes an open licence allows.
UNKNOWN_RIGHTS = {"class": "in_copyright", "licence": "not verified",
                  "basis": "no rights entry came with the graph it was harmonized from; taken as in copyright"}
FILE_SLUG = re.compile(r"[a-z0-9][a-z0-9._-]*")         # a source's part file name (commons.contribute)
# A name or label differing between two curations of one shared record is another name, not a disagreement about the
# science: reported apart, the held one kept.
NAMING = frozenset({"name", "label", "title", "aliases", "synonyms"})
RIGHTS_HEAD = ("# Rights of the sources of this graph (scale.rights; scale evidence report): one entry per source.\n"
               "# A source without an entry counts as in copyright. limits: no text of a source in copyright is quoted\n"
               "# (0 characters); its quotes are kept as sha256 and length, which anyone holding the source restores.\n")


def load_input(path: str | Path) -> dict:
    """A graph to harmonize: a document file, or a folder kept as parts (with its rights.yaml when it has one)."""
    p = Path(path)
    if p.is_dir():
        doc = graphparts.build_folder(p)
        rp = p / "rights.yaml"
    else:
        doc = load_doc(p)
        rp = p.parent / "rights.yaml"
    entries = rights.load_rights(rp) if rp.is_file() else {}
    return {"name": str(path), "doc": doc, "rights": entries}


def _version_key(v: str):
    from .versions import parse_version
    return parse_version(v)


def _target_version(inputs: list[dict], version: str | None, repo) -> str:
    from .pgraph_migrate import route
    if version:
        return version
    head = pgraph.load_spec(pgraph.spec_for(repo, None, None, None))["version"]
    known = [v for v in {(i["doc"].get("graph") or {}).get("schema_version") for i in inputs} if v]
    known = [v for v in known if v == head or route(v, head) is not None]
    if not known:
        raise ScaleError("no input pins a schema version the tools hold: give --version")
    return max(known, key=_version_key)


def _to_version(doc: dict, to: str, repo) -> tuple[dict | None, dict | None, str]:
    """(the document at version ``to``, the upgrade report or None, why it was left out or "")."""
    from . import upgrade
    have = (doc.get("graph") or {}).get("schema_version")
    if have == to:
        return doc, None, ""
    if have and _version_key(have) > _version_key(to):
        return None, None, (f"pins scale-catal {have}, newer than the target's {to}: the target moves first "
                            "(scale graph upgrade, the upgrade-curation skill), or this graph is left out")
    try:
        rep, new = upgrade.plan(doc, Path(repo), to=to)
    except ScaleError as e:
        return None, None, str(e)
    if new is None or rep["after"]["errors"]:
        why = "; ".join(f"{e.get('record')}: {e.get('message')}" for e in (rep.get("after") or {}).get("error_examples", [])[:3])
        why = why or "; ".join(str(x) for x in (rep.get("blocked") or [])[:3])
        return None, rep, f"its upgrade to {to} stops or does not validate ({why or 'see the upgrade report'})"
    return new, rep, ""


def _upgrade_summary(rep: dict | None) -> dict | None:
    if not rep:
        return None
    from collections import Counter
    verdicts = Counter(s["verdict"] for s in rep.get("steps") or [])
    wl = rep.get("worklist") or {}
    return {"from": rep.get("from"), "to": rep.get("to"), "steps": dict(verdicts),
            "worklist_records": wl.get("records", 0), "worklist_sources": wl.get("sources", 0)}


def _owned(doc: dict) -> tuple[dict, int]:
    """The document with every record that only one source states moved under that source (``<ns>/<slug>/…``), and
    how many moved. A graph curated outside a parts folder may name its records without the source
    (``<ns>/computation/cu-111``): such a record would count as shared, travel without its own context and, worse,
    merge by id with another graph's different ``cu-111``. A record whose evidence cites one source only is that
    source's; a record citing several sources, or none (a species, a variable, a person), stays shared and merges by
    identity. Every string equal to a moved id follows."""
    sids = {n["id"]: n["id"].split("/source/", 1)[1] for n in commons.sources_of(doc) if "/source/" in n["id"]}
    owner = graphparts._owner_fn(sids)
    taken = {r["id"] for r in (doc.get("nodes") or []) + (doc.get("links") or [])}
    whose = {}                                      # a record id -> the source it would move under
    for n in doc.get("nodes") or []:
        if owner(n["id"]):
            continue
        cited = {e.get("source") for e in (n.get("props") or {}).get("evidence") or [] if isinstance(e, dict)}
        if len(cited) == 1 and next(iter(cited)) in sids and n["id"].startswith(next(iter(cited)).split("/source/", 1)[0] + "/"):
            whose[n["id"]] = next(iter(cited))
    # a record linked to another source's record stays shared: a link between two sources has no part to go to
    links = doc.get("links") or []
    while True:
        at = lambda rid: owner(rid) or whose.get(rid)
        clash = {e for lk in links if at(lk["source"]) and at(lk["target"]) and at(lk["source"]) != at(lk["target"])
                 for e in (lk["source"], lk["target"]) if e in whose}
        if not clash:
            break
        for e in clash:
            del whose[e]
    ids = {}
    for rid, sid in sorted(whose.items()):
        ns = sid.split("/source/", 1)[0]
        new = f"{ns}/{sids[sid]}/{rid[len(ns) + 1:]}"
        if new not in taken:
            ids[rid] = new
            taken.add(new)
    return (commons._rename(doc, ids) if ids else doc), len(ids)


def _subset(parts: dict, slug: str) -> dict:
    """``graphparts.subset`` of one source, with the shared records its records name in their properties too (a
    dataset, a variable, a model a value refers to) and what those name in turn, and the shared records and links
    between shared records that cite it, so that nothing it states or refers to is left behind; in shared records
    only this source's evidence, and no link between shared records that cites only other sources.""" 
    sub = graphparts.subset(parts, [slug])
    sid = parts["sources"][slug]["source"]
    shared = {n["id"]: n for n in parts["shared"]["nodes"]}
    have = {n["id"] for n in sub["shared"]["nodes"]}

    def mine(rec: dict) -> dict:
        ev = (rec.get("props") or {}).get("evidence")
        if not ev:
            return rec
        kept = [e for e in ev if isinstance(e, dict) and e.get("source") == sid]
        props = {k: v for k, v in rec["props"].items() if k != "evidence"}
        return {**rec, "props": {**props, "evidence": kept} if kept else props}
    def cited(rec: dict) -> set:
        return {e.get("source") for e in (rec.get("props") or {}).get("evidence") or [] if isinstance(e, dict)}
    # what the shared records hold of this source's own: a shared record or a link between shared records citing it
    # travels with it, its ends with it, though no link of the source reaches them
    links = {lk["id"]: lk for lk in parts["shared"]["links"]}
    own_links = [lk for lk in parts["shared"]["links"] if sid in cited(lk)]
    more = ({n for n, rec in shared.items() if sid in cited(rec)}
            | {e for lk in own_links for e in (lk["source"], lk["target"]) if e in shared}) - have
    sub["shared"]["nodes"] += [mine(shared[i]) for i in sorted(more)]
    have |= more
    # a link between shared records goes with the sources it cites (with their evidence), or with every source that
    # reaches both its ends when it cites none; never with a source it does not cite, stripped of its evidence. What
    # the records and those links name in their properties comes too, until nothing new is named.
    own = sub["sources"][slug]["nodes"] + sub["sources"][slug]["links"]
    while True:
        kept = [lk for lk in links.values()
                if lk["source"] in have and lk["target"] in have and (not cited(lk) or sid in cited(lk))]
        named = {x for r in own + [shared[i] for i in have] + kept for x in graphparts._strings(r.get("props") or {})}
        more = {x for x in named if x in shared} - have
        if not more:
            break
        sub["shared"]["nodes"] += [mine(shared[i]) for i in sorted(more)]
        have |= more
    sub["shared"]["links"] = [mine(lk) for lk in kept]
    return sub


def _scoped(doc: dict, sid: str, slug: str) -> dict:
    """The one-source document with every link id under its source (``<ns>/<slug>/…``). Graphs curated apart reuse
    local link ids (``<ns>/link/14``), which collide once both are moved into the target's namespace; a link's id
    names nothing outside the graph, and every string equal to a renamed id follows (``commons._rename``). A link the
    target holds already (the same ends and type) is still a repeat, whatever its id."""
    ns = sid.split("/source/", 1)[0]
    own = f"{ns}/{slug}/"
    ids = {}
    for lk in doc.get("links") or []:
        i = lk["id"]
        if not i.startswith(own):
            ids[i] = own + (i[len(ns) + 1:] if i.startswith(ns + "/") else re.sub(r"[^A-Za-z0-9_.-]+", "-", i))
    return commons._rename(doc, ids) if ids else doc


def _orphans(parts: dict, doc: dict, work: Path, tns: str, reached: set[str]) -> dict:
    """The graph's shared records no source reaches (no link, no reference, no evidence names them) carried into the
    target too, so that nothing curated is dropped unseen: moved into its namespace, unless the target holds the same
    id or identity. The graph's own steward and project stay out, as for a contribution. Returns what was carried and
    what was held already; the reviewer may prune them."""
    head = (doc.get("graph") or {}).get("stewardship") or {}
    drop = {head.get("project"), *(head.get("contributed_by") or [])} - {None}
    lonely = [n for n in parts["shared"]["nodes"] if n["id"] not in reached and n["id"] not in drop]
    if not lonely:
        return {"carried": 0, "held_already": 0}
    tparts = graphparts.read_parts(work)
    shared = tparts["shared"]
    gid = (parts["header"].get("graph") or {}).get("graph_id") or ""
    ns = gid.split("/graph/", 1)[0] if "/graph/" in gid else gid.rsplit("/graph", 1)[0] if gid.endswith("/graph") else None
    have = {n["id"] for n in shared["nodes"]}
    known = {k for n in shared["nodes"] for k in commons._identity(n)}
    carried = held = 0
    for n in lonely:
        nid = tns + n["id"][len(ns):] if ns and n["id"].startswith(ns + "/") else n["id"]
        if nid in have or any(k in known for k in commons._identity(n)):
            held += 1
            continue
        shared["nodes"].append({**n, "id": nid})
        have.add(nid)
        known |= set(commons._identity(n))
        carried += 1
    if carried:
        (work / graphparts.PARTS / graphparts.SHARED).write_text(dump_canonical(graphparts._sorted(shared)), encoding="utf-8")
    return {"carried": carried, "held_already": held}


def _reslug(doc: dict, sid: str, slug: str, new: str) -> dict:
    """The one-source document with its source under another slug (``<ns>/source/<new>``, ``<ns>/<new>/…``): two
    graphs may give two different papers the same local slug; the second takes the first free ``<slug>-<n>``."""
    ns = sid.split("/source/", 1)[0]
    old_pre, new_pre = f"{ns}/{slug}/", f"{ns}/{new}/"
    ids = {sid: f"{ns}/source/{new}"}
    for r in (doc.get("nodes") or []) + (doc.get("links") or []):
        if r["id"].startswith(old_pre):
            ids[r["id"]] = new_pre + r["id"][len(old_pre):]
    return commons._rename(doc, ids)


def _elsewhere(doc: dict, ns: str, tns: str, input_ids: set[str]) -> dict:
    """The one-source document with its references to the other records of the same graph (another source's, outside
    this document) moved into the target's namespace, where those records go; its own records ``commons.contribute``
    moves itself."""
    own = {r["id"] for r in (doc.get("nodes") or []) + (doc.get("links") or [])}
    ids = {i: tns + i[len(ns):] for i in input_ids - own if i.startswith(ns + "/")}
    return commons._rename(doc, ids) if ids and ns != tns else doc


def _new_folder(base: dict, folder: Path, name: str, entries: dict[str, dict], title: str | None, description: str | None) -> dict:
    """A parts folder (written in ``folder``, the working copy) started from ``base`` (already at the target
    version): its sources, capped, in its namespace; ``name`` (the target folder's) names a graph its id leaves unnamed."""
    every = {sid: {"quote_chars": 0, "source_chars": 0, **e} for sid, e in entries.items()}
    capped, _ = rights.cap(base, every)
    parts = graphparts.split(capped)
    g = parts["header"].setdefault("graph", {})
    if title:
        g["title"] = title
    if description:
        g["description"] = description
    gid = g.get("graph_id") or ""
    if "/graph/" not in gid:                         # <ns>/graph alone: the new folder names the graph
        if not gid.endswith("/graph"):
            raise ScaleError(f"{gid!r}: the first graph names no graph_id <ns>/graph/<name>, so the new folder has no "
                             "namespace (start from an existing folder with --into)")
        g["graph_id"] = f"{gid}/{re.sub(r'[^a-z0-9-]+', '-', name.lower()).strip('-') or 'harmonized'}"
    graphparts.write_parts(parts, folder)
    data = {"limits": {"quote_chars": 0, "source_chars": 0}, "sources": entries}
    (folder / "rights.yaml").write_text(RIGHTS_HEAD + dump_yaml(data), encoding="utf-8")
    return parts


def harmonize(paths: list[str | Path], into: str | Path, repo, version: str | None = None,
              rights_file: str | Path | None = None, contributor: str | None = None, on: str | None = None,
              title: str | None = None, description: str | None = None) -> dict:
    """The report of harmonizing the graphs at ``paths`` into the parts folder ``into`` (existing, or new), and the
    files that would change, and each upgraded graph's upgrade report: ``{"report", "files", "upgrades"}``."""
    if not paths:
        raise ScaleError("give the graphs to harmonize")
    inputs = [load_input(p) for p in paths]
    given = rights.load_rights(rights_file) if rights_file else {}
    into = Path(into)
    exists = (into / graphparts.PARTS / graphparts.HEADER).is_file()
    work = Path(tempfile.mkdtemp(prefix="scale-harmonize-"))
    try:
        if exists:
            shutil.copytree(into, work, dirs_exist_ok=True)
            target = (graphparts.read_parts(work)["header"].get("graph") or {}).get("schema_version")
            if version and version != target:
                raise ScaleError(f"{into} is at scale-catal {target}: move it first (scale graph upgrade), or omit --version")
        else:
            target = _target_version(inputs, version, repo)
        report = {"target": {"folder": str(into), "new": not exists, "schema_version": target}, "inputs": [],
                  "sources": [], "conflicts": [], "merged_shared": [], "totals": {}}
        upgrades = {}                                    # each upgraded graph's own report (upgrade-curation reads it)
        before = {n["id"] for n in graphparts.build_folder(work)["nodes"]} if exists else set()
        started = exists                                 # a new folder starts from the first graph that can be brought to the version
        for inp in inputs:
            doc = inp["doc"]
            entry_of = {**inp["rights"], **given}
            row = {"graph": inp["name"], "title": (doc.get("graph") or {}).get("title"),
                   "schema_version": (doc.get("graph") or {}).get("schema_version"),
                   "sources": len(commons.sources_of(doc)), "records": len(doc.get("nodes") or []),
                   "links": len(doc.get("links") or [])}
            at, rep, why = _to_version(doc, target, repo)
            row["upgrade"] = _upgrade_summary(rep)
            if rep:
                upgrades[inp["name"]] = rep
            if at is None:
                row["status"], row["why"] = "left out", why
                report["inputs"].append(row)
                continue
            at, row["records_moved_under_their_source"] = _owned(at)
            if not started:                              # the new folder starts from this graph
                started = True
                sids = [n["id"] for n in commons.sources_of(at)]
                entries = {s: {kk: v for kk, v in (entry_of.get(s) or UNKNOWN_RIGHTS).items()
                               if kk in ("class", "licence", "basis", "text_chars")} for s in sids}
                _new_folder(at, work, into.name, entries, title, description)
                exists_now = graphparts.read_parts(work)
                for s in sids:
                    report["sources"].append({"graph": inp["name"], "source": s, "status": "added (base)",
                                              "rights": "given" if s in entry_of else "unknown: in copyright"})
                row["status"] = "base of the new folder"
                row["namespace"] = commons._namespace(exists_now)
                report["inputs"].append(row)
                continue
            try:
                parts = graphparts.split(at)
            except ScaleError as e:
                row["status"], row["why"] = "left out", str(e)
                report["inputs"].append(row)
                continue
            added = dup = failed = 0
            tns = commons._namespace(graphparts.read_parts(work))
            input_ids = {r["id"] for r in (at.get("nodes") or []) + (at.get("links") or [])}
            # a source naming another source's record of the same graph (a value comparing with it) is retried once
            # the others are in: in the order they come, the record it names may not be there yet
            pending, last_try, reached = sorted(parts["sources"]), False, set()
            while pending:
                retry = []
                for slug in pending:
                    sid = parts["sources"][slug]["source"]
                    sub = _subset(parts, slug)
                    reached |= {n["id"] for n in sub["shared"]["nodes"]}
                    one = _scoped(graphparts.build(sub), sid, slug)
                    one = _elsewhere(one, sid.split("/source/", 1)[0], tns, input_ids)
                    entry = entry_of.get(sid)
                    out = {"graph": inp["name"], "source": sid,
                           "rights": "given" if entry else "unknown: in copyright"}
                    taken = {p.stem for p in (work / graphparts.PARTS / graphparts.SOURCES).glob("*.json")}
                    fit = slug if FILE_SLUG.fullmatch(slug) else re.sub(r"[^a-z0-9._-]+", "-", slug.lower()).strip("-._") or "source"
                    if (fit != slug or fit in taken) and not commons.find(one, graphparts.read_parts(work)):
                        # a slug that is no file name (a DOI's parentheses), or another paper's slug: the first free one
                        new = fit if fit not in taken else next(f"{fit}-{k}" for k in range(2, 10_000) if f"{fit}-{k}" not in taken)
                        one = _reslug(one, sid, slug, new)
                        out["slug_renamed"] = f"{slug} -> {new}"
                    try:
                        res = commons.contribute(one, work, entry or dict(UNKNOWN_RIGHTS), repo, contributor=contributor, on=on)
                    except ScaleError as e:
                        if not last_try and "does not resolve" in str(e):
                            retry.append(slug)
                            continue
                        out.update(status="failed", why=str(e))
                        failed += 1
                        report["sources"].append(out)
                        continue
                    if res.get("already"):
                        out.update(status="already held", matches=res["already"])
                        dup += 1
                        report["sources"].append(out)
                        continue
                    commons.write(res, work)
                    added += 1
                    out.update(status="added", as_id=res["source"], records=res["records"]["nodes"], links=res["records"]["links"],
                               triples=res["records"]["triples"], shared_added=len(res["shared_added"]),
                               shared_merged=len(res["shared_with_new_evidence"]),
                               repeats={"records": len(res["repeats"]["records"]), "links": res["repeats"]["links"],
                                        "values": res["repeats"]["values"]},
                               conflicts=len(res["conflicts"]), quotes=res["quotes"])
                    report["sources"].append(out)
                    report["conflicts"] += [{**c, "source": res["source"], "graph": inp["name"]} for c in res["conflicts"]]
                    report["merged_shared"] += [{**r, "source": res["source"]} for r in res["repeats"]["records"]]
                pending, last_try = retry, True
            row["orphans"] = _orphans(parts, at, work, tns, reached)
            row.update(status="harmonized", added=added, already_held=dup, failed=failed)
            report["inputs"].append(row)
        if not (work / graphparts.PARTS / graphparts.HEADER).is_file():
            raise ScaleError("no graph could be harmonized: " + "; ".join(f"{i['graph']}: {i.get('why')}" for i in report["inputs"]))
        built = graphparts.build_folder(work)
        spec = pgraph.load_spec(pgraph.spec_for(repo, target, None, built))
        val = pgraph.validate(built, spec)
        held = rights.report(built, rights.load_rights(work / "rights.yaml") if (work / "rights.yaml").is_file() else {})
        report["validation"] = {"errors": len(val.errors), "warnings": len(val.warnings), "quotes_within_cap": held["ok"],
                                "error_examples": val.errors[:10]}
        st = [s["status"] for s in report["sources"]]
        report["totals"] = {"graphs": len(inputs), "graphs_left_out": sum(i["status"] == "left out" for i in report["inputs"]),
                            "sources_added": sum(s.startswith("added") for s in st), "already_held": st.count("already held"),
                            "failed": st.count("failed"),
                            "conflicts": sum(c["property"] not in NAMING for c in report["conflicts"]),
                            "other_names": sum(c["property"] in NAMING for c in report["conflicts"]),
                            "shared_merged_by_identity": len(report["merged_shared"]),
                            "orphans_carried": sum((i.get("orphans") or {}).get("carried", 0) for i in report["inputs"]),
                            "records": len(built["nodes"]), "links": len(built["links"]),
                            "records_new": len({n["id"] for n in built["nodes"]} - before)}
        return {"report": report, "files": _changed(into, work), "upgrades": upgrades}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _changed(into: Path, work: Path) -> dict[str, str]:
    """The files of the working copy that differ from (or are not in) the target folder."""
    files = {}
    for p in sorted(work.rglob("*")):
        if p.is_file() and p.suffix in (".json", ".yaml"):
            rel = p.relative_to(work).as_posix()
            text = p.read_text(encoding="utf-8")
            old = into / rel
            if not old.is_file() or old.read_text(encoding="utf-8") != text:
                files[rel] = text
    return files


def write(result: dict, into: str | Path) -> list[str]:
    into = Path(into)
    for rel, text in result["files"].items():
        (into / rel).parent.mkdir(parents=True, exist_ok=True)
        (into / rel).write_text(text, encoding="utf-8")
    return sorted(result["files"])


def render(r: dict) -> str:
    """The report as Markdown: what a reviewer reads in the pull request."""
    t, tot = r["target"], r["totals"]
    o = [f"# Harmonized into {t['folder']} (scale-catal {t['schema_version']}{', a new folder' if t['new'] else ''})", "",
         f"{tot['graphs']} graphs, {tot['graphs_left_out']} left out; {tot['sources_added']} sources added, "
         f"{tot['already_held']} already held, {tot['failed']} failed; {tot['shared_merged_by_identity']} shared records "
         f"merged by identity; {tot['conflicts']} values differ from the held records and were not written, "
         f"{tot.get('other_names', 0)} other names given. "
         f"The graph: {tot['records']} records ({tot['records_new']} new), {tot['links']} links.", "",
         f"Validation: **{r['validation']['errors']} errors**, {r['validation']['warnings']} warnings; quotes within "
         f"the cap: {'yes' if r['validation']['quotes_within_cap'] else '**no**'}.", "", "## Graphs", "",
         "| graph | pinned | sources | upgrade | outcome |", "|---|---|---|---|---|"]
    for i in r["inputs"]:
        up = i.get("upgrade")
        ups = (f"{up['from']} → {up['to']}: " + ", ".join(f"{n} {v}" for v, n in sorted(up["steps"].items()))
               + (f"; worklist {up['worklist_records']} records" if up.get("worklist_records") else "")) if up else "none"
        out = i["status"] + (f" ({i.get('added', 0)} added, {i.get('already_held', 0)} already held, {i.get('failed', 0)} failed)"
                             if i["status"] == "harmonized" else f": {i['why']}" if i.get("why") else "")
        o.append(f"| {i['graph']} | {i['schema_version']} | {i['sources']} | {ups} | {out} |")
    held = [s for s in r["sources"] if s["status"] == "already held"]
    if held:
        o += ["", "## Sources held already (the first curation kept)", ""]
        o += [f"- {s['source']} ({s['graph']}): the same {', '.join(s['matches'][0]['by'])} as {s['matches'][0]['source']}"
              for s in held]
    renamed = [s for s in r["sources"] if s.get("slug_renamed")]
    if renamed:
        o += ["", "## Sources given another slug (another paper held it, or it is no file name)", ""]
        o += [f"- {s['source']} ({s['graph']}): {s['slug_renamed']}" for s in renamed]
    bad = [s for s in r["sources"] if s["status"] == "failed"]
    if bad:
        o += ["", "## Sources that could not be added", ""] + [f"- {s['source']} ({s['graph']}): {s['why']}" for s in bad]
    if tot.get("orphans_carried"):
        o += ["", f"## Records nothing links, refers to or cites ({tot['orphans_carried']} carried)", "",
              "Shared records of the graphs that no source reaches, carried so that nothing curated is dropped unseen; "
              "the reviewer may prune them."]
    unknown = [s for s in r["sources"] if s.get("rights", "").startswith("unknown") and s["status"].startswith("added")]
    if unknown:
        o += ["", f"## Rights to confirm ({len(unknown)} sources taken as in copyright, no quote kept)", "",
              "Give their real entries (`--rights`) to keep what an open licence allows."]
    values = [c for c in r["conflicts"] if c["property"] not in NAMING]
    names = [c for c in r["conflicts"] if c["property"] in NAMING]
    if values:
        o += ["", "## Values that differ (not written; for the reviewer)", "", "| record | property | held | given | from |",
              "|---|---|---|---|---|"]
        o += [f"| {c['record']} | {c['property']} | {_short(c['held'])} | {_short(c['given'])} | {c['source']} |"
              for c in values[:60]]
    if names:
        o += ["", "## Other names given for held records (the held name kept)", ""]
        o += [f"- {c['record']}: {_short(c['given'])} (held: {_short(c['held'])}; from {c['source']})" for c in names[:60]]
    if r["merged_shared"]:
        o += ["", "## Shared records merged by identity", ""]
        o += [f"- {m['given']} → {m['held']}" for m in r["merged_shared"][:60]]
    if r["validation"]["error_examples"]:
        o += ["", "## Validation errors", ""] + [f"- {e.get('record')}: {e.get('message')}" for e in r["validation"]["error_examples"]]
    return "\n".join(o) + "\n"


def _short(v, n: int = 60) -> str:
    s = dump_canonical(v).strip() if isinstance(v, (dict, list)) else str(v)
    s = s.replace("|", "\\|").replace("\n", " ")
    return s if len(s) <= n else s[: n - 1] + "…"
