"""The ``scale`` command-line interface."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

from . import __version__, layout
from .util import ScaleError, find_repo_root, list_docs, load_doc, load_yaml, to_json, write_json
from .versions import normalize_release_id


# ---------------------------------------------------------------- helpers

def _repo(args) -> Path:
    return Path(args.repo).resolve() if getattr(args, "repo", None) else find_repo_root()


def _emit(data, args, markdown: str | None = None) -> None:
    fmt = getattr(args, "format", "json")
    text = markdown if (fmt == "markdown" and markdown is not None) else (to_json(data) if not isinstance(data, str) else data)
    if getattr(args, "out", None):
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text + ("\n" if not text.endswith("\n") else ""), encoding="utf-8")
        print(f"wrote {args.out}")
    else:
        print(text)


def _source_texts(pairs: list[str] | None) -> dict[str, str]:
    import html
    out = {}
    for p in pairs or []:
        sid, _, path = p.partition("=")
        if not path:
            raise ScaleError(f"--source-text expects <source-id>=<file>, got {p!r}")
        out[sid] = html.unescape(Path(path).read_text(encoding="utf-8", errors="ignore"))
    return out


# ---------------------------------------------------------------- commands

def cmd_graph_migrate(args):
    from . import pgraph
    from .pgraph_migrate import STEPS, raise_version
    from .util import write_canonical
    doc = load_doc(args.file)
    manifest = pgraph.spec_path(_repo(args), args.spec, doc)
    spec = pgraph.load_spec(manifest)
    have = (doc.get("graph") or {}).get("schema_version")
    if have == spec["version"]:
        raise ScaleError(f"{args.file} is already at scale-catal {have}")
    if have not in STEPS:
        raise ScaleError(f"{args.file} pins scale-catal {have}; migrations run along the steps {sorted(STEPS) or '(none yet)'} "
                         f"to {spec['version']}")
    new, rep = raise_version(doc, spec["version"], spec)
    rep["validation"] = pgraph.validate(new, spec).as_dict()["summary"]
    write_canonical(Path(args.dest), new)
    rep["written"] = args.dest
    _emit(rep, args)
    return 0 if rep["validation"]["error"] == 0 else 1


def cmd_graph_upgrade(args):
    """On demand: what a newer schema version means for a graph (markdown report and JSON worklist), and with --write
    the mechanical upgrade (tools/upgrade.py)."""
    from . import upgrade
    from .util import write_json
    doc = load_doc(args.graph)
    res, new = upgrade.plan(doc, _repo(args), args.to, args.spec, args.enrich)
    name = Path(args.graph).name.removesuffix(".json").removesuffix(".graph")
    stem = Path(args.report_dir) / f"upgrade-{name}-{res['from']}-to-{res['to']}"
    stem.parent.mkdir(parents=True, exist_ok=True)
    md, js = stem.parent / f"{stem.name}.md", stem.parent / f"{stem.name}.json"
    md.write_text(upgrade.render(res), encoding="utf-8")
    write_json(js, res)
    out = {"from": res["from"], "to": res["to"], "report": str(md), "worklist": str(js), "blocked": res["blocked"],
           "verdicts": dict(Counter(s["verdict"] for s in res["steps"]))}
    if new is not None:
        out.update({"errors_after": res["after"]["errors"], "checklist_new": res["checklist"]["new"],
                    "values_needing_a_context": res["comparability"]["values_now_needing_a_context"],
                    "reread": {"records": res["worklist"]["records"], "sources": res["worklist"]["sources"]}})
    if args.write or args.write_to:
        if new is None:
            raise ScaleError(f"not written: the upgrade stops ({res['blocked']}); see {md}")
        if res["after"]["errors"]:
            raise ScaleError(f"not written: {res['after']['errors']} validation errors after the upgrade; see {md}")
        out["written"] = str(upgrade.write(new, Path(args.write_to or args.graph)))
    print(to_json(out))


def cmd_graph_validate(args):
    from . import pgraph
    reports, versions = {}, {}
    for f in args.files:
        doc = load_doc(f)
        spec = pgraph.load_spec(pgraph.spec_for(_repo(args), doc.get("graph", {}).get("schema_version"), args.spec, doc))
        versions[f] = spec
        rep = pgraph.validate(doc, spec, _source_texts(args.source_text))
        reports[f] = rep.as_dict()
    if args.format == "json":
        _emit(reports if len(reports) > 1 else next(iter(reports.values())), args)
    else:
        for f, r in reports.items():
            spec = versions[f]
            print(f"{f}: {spec.get('schema', 'scale-catal')} {spec['version']} ({spec['status']}): {'VALID' if r['valid'] else 'INVALID'} "
                  f"{ {k: r['summary'][k] for k in ('error', 'warning')} } {r['counts']}")
            for i in r["errors"][:50] + (r["warnings"][:20] if args.verbose else []):
                print(f"  {i['record']}: {i['message']}")
            bal = r.get("balance")
            if bal:                                 # atom and charge balance of reactions and steps (advisory, never rewritten)
                print(f"  balance: {bal['checked']} reactions and steps with participants; atoms {bal['atoms']}, "
                      f"charge {bal['charge']}")
                for b in bal["records"] if args.verbose else []:
                    for check in ("atoms", "charge"):
                        if b[check]["status"] == "not_checkable":
                            print(f"    {b['record']}: {check} not checkable: {'; '.join(b[check]['missing'])}")
            lc = r["summary"].get("source_lifecycle")
            if lc:                                  # notices recorded: what rests on retracted sources (flagged, not rewritten)
                print(f"  source lifecycle: sources {lc['sources_by_status'] or 'with no notice'}, {lc['sources_checked']} checked; "
                      f"records resting on retracted sources: {lc['rests_on_retracted_source']} only, "
                      f"{lc['partially_rests_on_retracted_source']} in part")
            what = "domain" if (r.get("conformance") or {}).get("declared_by") == "follows_domains" else "profile"
            for ref, c in ((r.get("conformance") or {}).get("profiles") or {}).items():
                rec = c["recommended"]
                frac = "n/a" if rec["fraction"] is None else f"{rec['fraction']:.0%}"
                ev, ap = c.get("evidence") or {}, c.get("applicability") or {}
                print(f"  {what} {ref}: {'CONFORMANT' if c['conformant'] else 'NOT CONFORMANT'}, "
                      f"{c['nodes_checked']} nodes checked, {len(c['violations'])} violations, "
                      f"{'should' if what == 'domain' else 'recommended'} filled {rec['filled']}/{rec['expected']} ({frac})"
                      + (f", evidence found {ev['found']}/{ev['expected']}" if ev.get("expected") else "")
                      + (f"; {'complete' if c.get('complete') else 'not complete'}" if "complete" in c else ""))
                if ap.get("unknown") or ap.get("exempt"):
                    print(f"    applicability: {ap.get('known', 0)} known, {ap.get('unknown', 0)} unknown, "
                          f"{ap.get('exempt', 0)} exempt")
                for u in (c.get("unknown") or [])[:20 if args.verbose else 5]:
                    print(f"    {u['record']}: applicability unknown (states no {', '.join(u['properties'])})")
                for v in c["violations"][:20 if args.verbose else 5]:
                    print(f"    {v['record']}: {v['message']}")
                for name, k in sorted((c.get("missing_evidence") or {}).items()):
                    print(f"    evidence {name} missing for {k} record{'s' if k != 1 else ''}")
    if not all(r["valid"] for r in reports.values()):
        raise SystemExit(1)


def cmd_graph_stats(args):
    from . import pgraph
    doc = load_doc(args.file)
    _emit(pgraph.stats(doc, args.label, args.property), args)


def cmd_graph_ground(args):
    from . import grounding
    doc = load_doc(args.file)
    _emit(grounding.ground(doc, _graph_spec(args, doc), args.mention, args.label, args.element, args.limit), args)


def cmd_graph_profile(args):
    from . import grounding, pgraph_query
    doc = load_doc(args.file)
    spec = _graph_spec(args, doc)
    ids = None
    if args.plan:
        if not args.var:
            raise ScaleError("--plan profiles the records of a variable: give --var")
        res = pgraph_query.run(doc, spec, {**load_doc(args.plan), "limit": 100000})
        ids = [b["record"] if isinstance(b, dict) else b for r in res.get("rows") or []
               for b in [(r.get("bound") or {}).get(args.var)] if b] or \
              [g["key"].get(args.var) for g in res.get("groups") or [] if isinstance(g["key"].get(args.var), str)]
    _emit(grounding.profile(doc, spec, args.label, args.edge, ids), args)


def cmd_graph_explain(args):
    from . import grounding
    doc = load_doc(args.file)
    from .passages import index_for
    plan = load_doc(args.plan)
    ix = index_for(_index_stem(args.file, None), doc) if isinstance(plan, dict) and plan.get("text") else None
    res = grounding.explain(doc, _graph_spec(args, doc), plan, evidence_index=ix)
    _emit(res, args)
    return 0 if res["ok"] else 1


def _search_adapter(args, doc):
    """(an index of ``doc`` built on first use, a search function as scale_search gives it) for retrieval and checks."""
    from .passages import index_for, search_quotes
    held = {}

    def index():
        if "ix" not in held:
            held["ix"] = index_for(_index_stem(args.file, None), doc)
        return held["ix"]

    def search(q, k, mode, before):
        years = {n["id"]: n["props"].get("year") for n in doc["nodes"] if n["label"] == "Source"}
        y = int(str(before)[:4]) if before else None
        where = (lambda it: years.get(it.get("source")) is not None and years[it["source"]] < y) if y else None
        return {"hits": search_quotes(index(), q, k=k, mode=mode, where=where)}
    return index, search


def cmd_graph_retrieve(args):
    from . import answering
    doc = load_doc(args.file)
    req = load_doc(args.request)
    index, search = _search_adapter(args, doc)
    needs = any(isinstance(r.get("plan"), dict) and r["plan"].get("text") for r in req.get("routes") or [] if isinstance(r, dict))
    _emit(answering.retrieve(doc, _graph_spec(args, doc), req.get("routes"), req.get("combine"), req.get("intent"),
                             search, index() if needs else None), args)


def cmd_graph_check_answer(args):
    from . import answering
    doc = load_doc(args.file)
    index, search = _search_adapter(args, doc)
    claims = load_doc(args.claims)
    needs = "text" in __import__("json").dumps(claims)
    answer = Path(args.answer).read_text() if args.answer else None
    res = answering.check_answer(doc, _graph_spec(args, doc), claims, search, evidence_index=index() if needs else None,
                                 answer=answer)
    _emit(res, args)
    return 0 if not res["summary"]["fail"] else 1


def cmd_graph_render_answer(args):
    from . import answering
    doc = load_doc(args.file)
    index, search = _search_adapter(args, doc)
    claims = load_doc(args.claims)
    needs = "text" in json.dumps(claims)
    res = answering.render_answer(doc, claims, args.lead, args.limits, spec=_graph_spec(args, doc), search=search,
                                  evidence_index=index() if needs else None, style=args.style)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(res["markdown"], encoding="utf-8")
        print(f"wrote {args.out}", file=sys.stderr)
    else:
        print(res["markdown"], end="")
    chk = res["check"]
    if chk["passes"] and not chk["unverifiable"]:
        print(f"check: passes ({chk['summary']['pass']} claims pass, {chk['summary']['own']} own)", file=sys.stderr)
        return 0
    if chk["passes"]:               # nothing failed, but some claims cannot be checked: said, with why
        print(f"check: passes, but {chk['unverifiable']} claims are unverifiable (say so in the answer's Limits)\n"
              + json.dumps(chk["failures"], indent=1, ensure_ascii=False), file=sys.stderr)
        return 0
    print("check: fix these, then render again\n" + json.dumps({k: v for k, v in chk.items() if k not in ("passes", "unverifiable") and v},
                                                               indent=1, ensure_ascii=False), file=sys.stderr)
    return 1


def cmd_graph_pattern(args):
    import json as _json
    from . import answering
    _emit(answering.pattern(args.name, _json.loads(args.params) if args.params else None), args)


def _viewer_doc(args, doc=None):
    from . import pgraph
    doc = load_doc(args.file) if doc is None else doc
    if args.viewer is None and not args.public:
        return doc
    # embargoes are read on --date or today (the earlier of the local and UTC dates), whichever is earlier: a later
    # date never opens one still in force
    return pgraph.filter_for(doc, args.viewer or [], pgraph.embargo_day(args.date, pgraph.embargo_today(), "--date"))


def _bundle_audience(args, doc) -> dict | None:
    """The audience a kg-bundle declares (kgbundle.export's ``access``): public with --public; with --as, the
    viewer's own, one project ({access: project, project}) or institutions ({access: institution, contributed_by});
    otherwise None, the graph's stewardship. A person, several projects, a mix or an id the graph does not hold has
    no stewardship to declare, so it is refused."""
    from . import pgraph
    if args.public and args.viewer:
        raise ScaleError("a kg-bundle has one audience: give --public or --as, not both")
    if args.public:
        return {"access": "public"}
    if args.viewer is None:
        return None
    declared = pgraph.view_audience(doc, args.viewer)          # the same audience scale graph filter's view declares
    if declared is not None:
        return declared
    labels = {n["id"]: n["label"] for n in doc["nodes"]}
    named = ", ".join(f"{v} ({labels.get(v) or 'not in the graph'})" for v in sorted(set(args.viewer)))
    raise ScaleError(f"--as {named}: a kg-bundle declares its audience as a stewardship, so name one project or "
                     "one or more institutions of the graph (for a person, their institution), or use --public; "
                     "scale graph filter --as filters for any viewer")


def cmd_graph_filter(args):
    if args.viewer is None and not args.public:
        raise ScaleError("name a viewer with --as <agent-or-project-id> (repeatable) or use --public")
    args.format = "json"
    _emit(_viewer_doc(args), args)


def cmd_graph_split(args):
    from . import graphparts as gp
    parts = gp.split(load_doc(args.file))
    if args.sources:
        names = args.sources[1:] if args.sources.startswith("@") else args.sources
        slugs = (Path(names).read_text(encoding="utf-8").split() if args.sources.startswith("@")
                 else [s for s in names.split(",") if s])
        parts = gp.subset(parts, slugs)
    root = gp.write_parts(parts, args.out)
    print(f"{len(parts['sources'])} sources and {len(parts['shared']['nodes'])} shared nodes in {root}")
    return 0


def _built_file(folder: Path, out: str | None) -> Path:
    if out:
        return Path(out)
    found = sorted(folder.glob("*.graph.json"))
    if len(found) > 1:
        raise ScaleError(f"{folder}: name the built graph with --out (found {len(found)} *.graph.json files)")
    return found[0] if found else folder / f"{folder.resolve().name}.graph.json"


def cmd_graph_build(args):
    from . import graphparts as gp
    from .util import write_canonical
    folder = Path(args.folder)
    doc, target = gp.build_folder(folder), _built_file(folder, args.out)
    if args.check:                       # the parts build (build_folder raised otherwise); a built copy is current
        if not target.is_file() or gp.same(doc, target):
            print(f"{folder}: the parts build ({len(doc['nodes'])} nodes, {len(doc['links'])} links)"
                  + (f"; {target.name} is current" if target.is_file() else ""))
            return 0
        print(f"{target} is not what its parts build: run scale graph build {folder}", file=sys.stderr)
        return 1
    write_canonical(target, doc)
    print(f"{target}: {len(doc['nodes'])} nodes, {len(doc['links'])} links")
    return 0


def cmd_graph_contribute(args):
    from . import commons
    from . import rights
    from .util import load_doc
    doc = load_doc(args.file)
    rpath = Path(args.rights) if args.rights else Path(args.file).parent / "rights.yaml"
    sid = next((n["id"] for n in commons.sources_of(doc)), None)
    entry = (rights.read_rights(rpath).get("sources") or {}).get(sid) if rpath.is_file() else None
    import datetime
    res = commons.contribute(doc, args.to, entry or {}, _repo(args), contributor=args.by,
                             on=datetime.date.today().isoformat() if args.by else None)
    if res.get("already"):
        for h in res["already"]:
            print(f"already in {args.to}: {h['source']} ({h['file']}), the same {', '.join(h['by'])}")
        return 1
    print(f"{res['source']}: {res['records']['triples']} triples ({res['records']['nodes']} records, "
          f"{res['records']['links']} links); "
          f"{len(res['shared_added'])} new shared records, {len(res['shared_with_new_evidence'])} with new evidence; "
          f"repeats discarded: {len(res['repeats']['records'])} records, {res['repeats']['links']} links, "
          f"{res['repeats']['values']} values; {len(res['conflicts'])} values differ from the held records; "
          f"quotes kept {res['quotes']['kept']}, withheld {res['quotes']['withheld']} ({res['class']})")
    if args.write:
        for rel in commons.write(res, args.to):
            print(f"wrote {Path(args.to) / rel}")
    else:
        print("dry run: --write writes " + ", ".join(sorted(res["files"])))
    return 0


def cmd_graph_export(args):
    from . import pgraph
    if args.to == "kg-bundle":
        from . import kgbundle
        if not args.out:
            raise ScaleError("a kg-bundle is a folder: give --out DIR")
        doc = load_doc(args.file)
        # the bundle declares its audience: the graph's stewardship, the public (--public) or the viewer's own (--as)
        access = _bundle_audience(args, doc)
        doc = _viewer_doc(args, doc)
        spec = pgraph.load_spec(pgraph.spec_for(_repo(args), doc["graph"].get("schema_version"), args.spec, doc))
        texts = {}
        for t in args.text or []:
            sid, _, rest = t.partition("=")
            fname, _, licence = rest.partition(":")
            if not licence.strip():      # shipping a text redistributes it: its licence is stated, never assumed
                raise ScaleError(f"--text {t}: name the text's licence, <source id>=<file>:<licence> (an SPDX id or the "
                                 "source's own licence statement; 'unknown' when it is not known)")
            texts[sid] = (Path(fname).name, Path(fname).read_text(encoding="utf-8"), licence.strip())
        bid = args.bundle_id or (doc["graph"].get("graph_id") or "scale-catal").split(":")[-1].replace("/", "-")
        lineage = _bundle_lineage(args)
        unshipped: list[str] = []
        # every bundle ships the scale-catal document it is made of, with the rights of the sources it quotes: queries
        # and answers read the full graph losslessly, never the format's display graph; quotes beyond a source's cap stop
        # the export (cap them first, scale evidence cap), never a bundle without its document
        from . import rights
        rf = rights.rights_file(args.file)
        document = rights.read_rights(rf) if rf else {"sources": {}}
        m = kgbundle.export(doc, spec, Path(args.out), bid, lineage.pop("version"), texts or None, created=args.created,
                          access=access, keep_less_open=args.keep_less_open, unshipped=unshipped, title=args.title,
                          document=document, **lineage)
        kgbundle.seal(Path(args.out))
        if m["export_report"].get("access_warning"):
            print(f"scale: warning: {m['export_report']['access_warning']}", file=sys.stderr)
        if m["export_report"].get("title_shortened"):
            print(f"scale: note: the bundle's title is {m['topic']!r}, the graph's title shortened (a host shows it as "
                  "the graph's name); give --title to name it, or a shorter graph title", file=sys.stderr)
        if unshipped:                    # named here only: bundle.json counts them
            print(f"scale: warning: --text not shipped for {', '.join(unshipped)}: the bundle does not "
                  "hold that source (withheld as less open than the bundle, filtered out, or not in the graph)", file=sys.stderr)
        print(json.dumps({"bundle": args.out, "counts": m["counts"], "export_report": m["export_report"]}, indent=1))
        return 0
    args.format = "json"
    doc = _viewer_doc(args)
    _emit(pgraph.to_neo4j_jsonl(doc), args)
    for lost in pgraph.neo4j_losses(doc):         # what the flat export cannot keep, said where it is made
        print(f"scale: note: {lost}", file=sys.stderr)


def _bundle_lineage(args) -> dict:
    """The release lineage of a kg-bundle export from its options: the previous release (ids frozen, recorded as the
    predecessor) or an earlier build whose ids to keep, the merge map of retired records and the corpus block."""
    from . import corpus as corpus_mod
    if args.previous and args.ids_from:
        raise ScaleError("give --previous (the previous release, recorded) or --ids-from (an earlier build whose ids to keep, "
                         "not recorded), not both")
    out: dict = {"version": args.version or "1.0.0"}
    for opt, key in ((args.previous, "previous"), (args.ids_from, "ids_from")):
        if opt:
            d = Path(opt)
            if not (d / "bundle.json").is_file():
                raise ScaleError(f"{d}: not a kg-bundle folder (no bundle.json)")
            out[key] = d
    if args.previous and not args.version:
        prev = json.loads((Path(args.previous) / "bundle.json").read_text()).get("version")
        raise ScaleError(f"a release after {prev} needs its own version: give --version (later than {prev})")
    if args.replaced:
        if not (args.previous or args.ids_from):
            raise ScaleError("--replaced lists retired records by their released ids: give --previous or --ids-from too")
        rmap = load_doc(args.replaced)
        if not isinstance(rmap, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in rmap.items()):
            raise ScaleError(f"{args.replaced}: a map of retired scale-catal id to the id of the record it was merged into")
        out["replaced"] = rmap
    if args.corpus:
        res = corpus_mod.check(corpus_mod.load(args.corpus))
        if not res["ok"]:
            raise ScaleError(f"{args.corpus}: the corpus manifest does not add up ({'; '.join(res['problems'][:5])}); "
                             "see scale corpus check")
        out["corpus"] = res["corpus"]
    return out


def cmd_corpus_check(args):
    from . import corpus
    res = corpus.check(corpus.load(args.manifest), tuple(args.included or corpus.INCLUDED), frozen_at=args.frozen_at,
                       description=args.description)
    args.format = "json"
    _emit(res, args)
    if not res["ok"]:
        raise SystemExit(1)


def cmd_source_start(args):
    from . import curate
    from .api import default_workspace
    from .audience import find_policy
    first = args.pdf or args.text
    slug = curate.slug_of(curate.normalize_doi(args.doi) if args.doi else None, Path(first) if first else None)
    pf = find_policy(Path.cwd())
    # inside a data repository the folder goes to its work/ (kept on the computer) and takes its default stewardship
    folder = Path(args.folder) if args.folder else (pf.parent / "work" / "sources" / slug if pf
                                                    else default_workspace() / slug)
    res = curate.start(folder, doi=args.doi, pdf=Path(args.pdf) if args.pdf else None,
                       text=Path(args.text) if args.text else None, domain=args.domain or None, version=args.version,
                       email=args.email, contributor=args.contributor, project=args.project, repo=_repo(args))
    print(to_json(res))


def cmd_source_map(args):
    from . import docmap
    print(to_json(docmap.write(Path(args.folder), [Path(p) for p in args.si or []])))


def cmd_source_check(args):
    from . import curate
    res = curate.check(Path(args.folder), _repo(args), derive_links=args.derive_links)
    print(to_json(res))
    if not res["ok"]:
        raise SystemExit(1)


def cmd_source_digest(args):
    """One paper's graph at a glance: its tests, conditions and results, whether SCALE's graphs report the same
    catalysts and reactions, its negative results, its claims, and what a person checks first (tools/digest.py)."""
    from .digest import digest_path
    d, md = digest_path(args.path, _repo(args), args.against)
    _emit(d, args, md)


def cmd_source_finish(args):
    from . import curate
    print(to_json(curate.finish(Path(args.folder), public=args.public, bundle=args.bundle, title=args.title,
                                repo=_repo(args))))


def cmd_pages_render(args):
    from . import pagereading
    only = [int(x) for x in args.only.split(",")] if args.only else None
    _emit(pagereading.render(args.pdf, args.source, args.pages, args.dpi, only, ocr=not args.no_ocr), args)


def cmd_pages_region(args):
    from . import pagereading
    _emit(pagereading.region(args.pages, args.source, args.page, [args.x0, args.y0, args.x1, args.y1], args.dpi,
                             args.transcription), args)


def cmd_pages_agree(args):
    from . import pagereading
    from .util import write_canonical
    doc = pagereading.load(args.doc)
    res = pagereading.agree(doc, args.pages)
    write_canonical(args.doc, doc)
    _emit({"document": args.doc, **res}, args)


def cmd_pages_check(args):
    from . import pagereading
    second = load_doc(args.second) if args.second else None
    warnings: list[str] = []
    errors = pagereading.check(pagereading.load(args.doc), args.pages, second, warnings)
    _emit({"document": args.doc, "ok": not errors, "errors": errors, "warnings": warnings}, args)
    if errors:
        raise SystemExit(1)


def cmd_pages_pending(args):
    from . import pagereading
    items = pagereading.pending(pagereading.load(args.doc), args.pages, crops=not args.no_crops)
    _emit({"document": args.doc, "pending": len(items), "regions": items}, args)


def cmd_pages_merge_second(args):
    from . import pagereading
    from .util import write_canonical
    doc = pagereading.load(args.doc)
    n = pagereading.merge_second(doc, load_doc(args.second))
    write_canonical(args.doc, doc)
    _emit({"document": args.doc, "second_readings": n}, args)


def cmd_pages_vector(args):
    from . import vectorfigure

    def floats(text, what):
        try:
            return [float(v) for v in text.split(",") if v.strip()]
        except ValueError as exc:
            raise ScaleError(f"{what} takes comma-separated numbers, got {text!r}") from exc
    region = floats(args.region, "--region")
    if len(region) != 4:
        raise ScaleError("--region takes x0,y0,x1,y1 (page fractions, origin top left)")
    _emit(vectorfigure.read_panel(args.pdf, args.page, region, floats(args.sample_x or "", "--sample-x") or None,
                                  args.x_scale, args.y_scale, args.max_points), args)


def cmd_pages_import(args):
    from . import pagereading
    _emit(pagereading.import_words(args.cache, args.pages, args.overwrite, args.written_here), args)


def _graph_spec(args, doc):
    from . import pgraph
    return pgraph.load_spec(pgraph.spec_for(_repo(args), doc["graph"].get("schema_version"), args.spec, doc))


def cmd_graph_describe(args):
    from . import pgraph
    hint = {"graph": {"follows_domains": [args.profile]}} if args.profile else None   # picks the domain that has it
    spec = pgraph.load_spec(pgraph.spec_path(_repo(args), args.spec, hint))
    _emit(pgraph.describe(spec, args.names or None, args.profile, _mapping_index(_repo(args))), args)


def _mapping_index(repo):
    """SCALE's terms mapped to ontology terms, by subject (none in a repository without the registry)."""
    from . import layout, mappings
    try:
        return mappings.index(repo) if (Path(repo) / layout.ONTOLOGY_REGISTRY).is_file() else None
    except ScaleError:
        return None


def cmd_schema_mappings(args):
    from . import mappings
    repo = _repo(args)
    if args.check:
        res = mappings.check(repo)
        if args.json:
            print(to_json(res))
        else:
            for e in res["errors"]:
                print(f"error   {e['where']}: {e['message']}")
            for w in res["warnings"]:
                print(f"warning {w['where']}: {w['message']}")
            n = sum(res["counts"].values())
            print(f"{n} mappings ({', '.join(f'{k} {v}' for k, v in res['counts'].items())}): "
                  + ("every one on a term of the schema and of a registered ontology" if res["ok"]
                     else f"{len(res['errors'])} error(s)"))
        return 0 if res["ok"] else 1
    layer = None if args.layer == "all" else args.layer
    if args.subdomains:
        _emit(mappings.subdomains(repo) if args.format == "json" else mappings.subdomains_text(repo), args)
        return 0
    if args.format == "sssom":
        if layer is None:
            raise ScaleError("--format sssom writes one layer's set: name it with --layer kernel or --layer catalysis")
        from .domains import schema_version
        _emit(mappings.sssom(repo, layer, schema_version(repo)), args)
        return 0
    _emit(mappings.rows(repo, layer) if args.format == "json" else mappings.text(repo, layer), args)
    return 0


def cmd_graph_verify(args):
    """The catalysis scale-catal manifest (domain/graph/scale-catal.yaml) and each of its frozen versions
    assemble, every frozen directory (the core's kernels, the catalysis versions) matches its SHA256SUMS,
    and every version's spec document keeps the digest the releases published for it (``spec_digests``)."""
    from . import pgraph
    from .schema_change import verify_frozen
    from .releases import spec_digest_stability
    repo = _repo(args)
    res = {"heads": [], "frozen": [], "sums": verify_frozen(repo)}
    digests: dict[tuple[str, str], str] = {}
    for name, man in layout.graph_manifests(repo, experimental=True).items():
        head = pgraph.load_spec(man)
        digests[(name, head["version"])] = pgraph.spec_sha256(head)
        res["heads"].append({"domain": name, "manifest": man.relative_to(repo).as_posix(), "version": head["version"],
                             "labels": len(head["nodes"]), "edges": len(head["edges"]),
                             "extension_prefixes": sorted(head.get("extension_prefixes") or {}),
                             "spec_sha256": digests[(name, head["version"])]})
        for m in sorted(layout.frozen_graph_dir(man).glob("scale-catal-*.yaml")):
            spec = pgraph.load_spec(m)
            want = m.stem.removeprefix("scale-catal-")
            digests[(name, spec["version"])] = pgraph.spec_sha256(spec)
            res["frozen"].append({"domain": name, "manifest": m.relative_to(repo).as_posix(), "version": spec["version"],
                                  "spec_sha256": digests[(name, spec["version"])], "ok": spec["version"] == want})
    res["spec_digests"] = spec_digest_stability(repo, digests)
    res["ok"] = res["sums"]["ok"] and bool(res["heads"]) and all(f["ok"] for f in res["frozen"]) and res["spec_digests"]["ok"]
    _emit(res, args)
    return 0 if res["ok"] else 1


def cmd_graph_spec(args):
    """Write the spec document of one version (or, with --all, of every version of the catalysis schema) as canonical JSON,
    with its sha256: the digest a reader binds a schema by, the same for a version as the head or frozen. With --expect,
    check that the version (the head unless --version) is the schema of that digest here (pgraph.identify): a version
    pinned with its digest is this repository's, or the command says it is not and exits 1."""
    from . import pgraph
    repo = _repo(args)
    if args.all and args.version:
        raise ScaleError("give --version or --all, not both")
    if args.expect:
        if args.all:
            raise ScaleError("--expect checks one version: give --version (default: the head), not --all")
        man = Path(pgraph.spec_path(repo, args.spec))
        res = pgraph.identify(man, args.version or str(load_yaml(man).get("version")), args.expect)
        print(to_json(res))
        return 0 if res["matches"] else 1
    every = layout.graph_manifests(repo, experimental=True)
    if args.domain:
        if args.domain not in every:
            raise ScaleError(f"no scale-catal schema for {args.domain!r}; use {', '.join(sorted(every))}")
        mans = {args.domain: every[args.domain]}
    elif args.spec or not args.all:
        man = Path(pgraph.spec_path(repo, args.spec))
        # a frozen version, a release's or a candidate's manifest is named by the domain it belongs to (catalysis)
        mans = {next((n for n, m in every.items() if m.resolve() == man.resolve()), layout.manifest_layer(man)): man}
    else:
        mans = every
    out = Path(args.out) if args.out else None
    rows = []
    for name, man in mans.items():
        held = dict(pgraph.spec_versions(man))
        if args.version and args.version not in held:
            raise ScaleError(f"{name} has no scale-catal {args.version} (versions: {', '.join(held)})")
        wanted = list(held) if args.all else [args.version or str(load_yaml(man).get("version"))]
        for v in wanted:
            spec = pgraph.load_spec(held[v])
            data = pgraph.spec_bytes(spec)
            row = {"domain": name, "version": v, "manifest": _rel(repo, held[v]), "sha256": hashlib.sha256(data).hexdigest(),
                   "bytes": len(data)}
            if out:
                dest = out / name / f"scale-catal-{v}.json" if args.all else out
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
                row["written"] = str(dest)
            rows.append(row)
    if out and args.all:                       # the digests beside the files, as in a frozen directory
        (out / "SHA256SUMS").write_text("".join(f"{r['sha256']}  {r['domain']}/scale-catal-{r['version']}.json\n"
                                                for r in rows))
    print(to_json(rows if args.all else rows[0]))


def _positive(text: str) -> int:
    """A whole number of at least 1 (a count of hits)."""
    try:
        n = int(text)
    except ValueError:
        n = 0
    if n < 1:
        raise argparse.ArgumentTypeError(f"a whole number of at least 1 (got {text!r})")
    return n


def _rel(repo: Path, p: Path) -> str:
    try:
        return Path(p).resolve().relative_to(Path(repo).resolve()).as_posix()
    except ValueError:
        return str(p)


def _index_stem(graph: str, explicit: str | None) -> Path:
    if explicit:
        return Path(explicit)
    g = Path(graph)
    return g.with_name(g.name.removesuffix(".json").removesuffix(".graph") + ".evidence")


def cmd_graph_index(args):
    from .passages import Index, evidence_items, graph_sha256
    doc = load_doc(args.file)
    ix = Index.build(evidence_items(doc), args.embedder, graph_sha256(doc))     # bound to this document
    stem = _index_stem(args.file, args.index)
    ix.save(stem)
    _emit({"index": f"{stem}.jsonl", "vectors": f"{stem}.i8", "terms": f"{stem}.terms", "items": len(ix.items), "embedder": ix.embedder_id,
           "dim": int(ix.vectors.shape[1]) if len(ix.items) else 0, "graph_sha256": ix.graph_sha256}, args)


def _federated_members(args) -> list[dict]:
    """The graphs of a call with ``--graph alias=file`` (repeated), each under the schema it pins (or --spec), with the
    spec digests ``--spec-sha256 alias=digest`` binds (:mod:`federation`)."""
    from . import federation
    from .passages import index_for
    pairs = federation.parse_graph_args(args.graph)
    expect = {}
    for x in getattr(args, "spec_sha256", None) or []:
        a, sep, d = x.partition("=")
        if not sep or a not in dict(pairs):
            raise ScaleError(f"--spec-sha256 expects <alias>=<sha256> for an alias --graph names (got {x!r})")
        expect[a] = d
    recorded = federation.recorded_digests(_repo(args))
    out = []
    for alias, path in pairs:
        m = federation.load_member(alias, path, lambda doc: _graph_spec(args, doc), expect_spec=expect.get(alias),
                                   recorded=recorded)
        if m.get("doc") is not None:
            m["index"] = lambda path=path, doc=m["doc"]: index_for(_index_stem(path, None), doc)
        out.append(m)
    return out


def cmd_graph_search(args):
    from . import pgraph
    from .passages import index_for
    from .pgraph_query import document_access
    if args.graph:
        from . import federation
        if args.query is not None or args.index:
            raise ScaleError("with --graph, give only the query (each graph's index is the one beside it)")
        res = federation.search(_federated_members(args), args.file, k=args.k, mode=args.mode,
                                published_before=args.published_before)
        md = "\n".join([f"# {args.file}", "", f"access: **{res['access']['level']}** (intersection)"
                        + (f" · {res['access']['note']}" if res["access"]["level"] != "public" else ""), ""]
                       + [f"{i}. [{h['graph']} #{h['rank_in_graph']}] {h['label']} {h['record_name']} — {h['source_year']}, "
                          f"{h['locator']}: “{h['text']}”" for i, h in enumerate(res["hits"], 1)]) + "\n"
        _emit(res, args, md)
        return 0
    if args.query is None:
        raise ScaleError("give a graph file and a query (or --graph alias=file ... and the query)")
    doc = load_doc(args.file)
    ix = index_for(_index_stem(args.file, args.index), doc)     # only an index of this document, else built from it
    nodes = {n["id"]: n for n in doc["nodes"]}
    links = {e["id"]: e for e in doc["links"]}
    years = {n["id"]: n["props"].get("year") for n in doc["nodes"] if n["label"] == "Source"}
    before = int(args.published_before[:4]) if args.published_before else None
    where = (lambda it: years.get(it.get("source")) is not None and years[it["source"]] < before) if before else None
    from .passages import search_quotes

    def name_of(rid):
        rec = nodes.get(rid) or links.get(rid)
        return (rec or {}).get("props", {}).get("name") or (rec or {}).get("type")
    hits = search_quotes(ix, args.query, k=args.k, mode=args.mode, where=where, name_of=name_of)   # one hit per quote
    for h in hits:
        h["source_year"] = years.get(h.get("source"))
    # the hits are the document's verbatim quotes: they go only where the whole document may go, as a query's answer
    access = document_access(doc, pgraph.embargo_today())       # the day every path reads embargoes on
    res = {"query": args.query, "mode": args.mode, "embedder": ix.embedder_id, "hits": hits, "access": access}
    md = "\n".join([f"# {args.query}", "", f"access: **{access['level']}**"
                     + (f" · {access['note']}" if access["level"] != "public" else ""), ""]
                    + [f"{i}. [{h['score']}] {h['label']} {h['record_name']} — {h['source_year']}, "
                       f"{h['locator']}: “{h['text']}”" + (f" (and {len(h['also'])} more citing it)" if h.get("also") else "")
                       for i, h in enumerate(hits, 1)]) + "\n"
    _emit(res, args, md)


def cmd_graph_query(args):
    from . import pgraph_query
    from .passages import index_for
    if args.graph:
        from . import federation
        if args.plan is not None or args.index:
            raise ScaleError("with --graph, give only the plan (each graph's index is the one beside it)")
        if args.format in ("summary", "model"):
            raise ScaleError(f"--format {args.format} reads one graph's result: a query across graphs gives json or markdown")
        res = federation.run(_federated_members(args), load_doc(args.file),
                             federation.load_identity_map(args.identity_map) if args.identity_map else None)
        _emit(res, args, federation.render_markdown(res))
        return 0 if res["status"] != "unavailable" else 1
    if args.identity_map:
        raise ScaleError("--identity-map identifies records across graphs: name them with --graph alias=file")
    if args.plan is None:
        raise ScaleError("give a graph file and a plan (or --graph alias=file ... and the plan)")
    doc = load_doc(args.file)
    spec = _graph_spec(args, doc)
    plan = load_doc(args.plan)
    ix = None
    if plan.get("text"):
        ix = index_for(_index_stem(args.file, args.index), doc)    # only an index of this document, else built from it
    res = pgraph_query.run(doc, spec, plan, ix)
    ok = 0 if res["status"] in ("answered", "no_matching_record", "missing_context", "schema_gap") else 1
    fmt = args.format or "summary"
    if fmt == "summary":            # the default: a short read first (what the result holds, no evidence)
        from .modelview import pack_summary
        out = pack_summary(res)
        if out.get("more"):
            out["more"] = {"next": "--format model (pages with evidence, --offset N) or --format json (all of it)",
                           "note": out["more"].get("note")}
        args.format = "json"
        _emit(out, args)
        return ok
    if fmt == "model":              # pages of the rows with their evidence, each quote and source once
        from .modelview import pack_query
        args.format = "json"
        _emit(pack_query(res, args.offset or 0, args.page_size, doc), args)
        return ok
    _emit(res, args, pgraph_query.render_markdown(res))
    return ok


def cmd_graph_compute(args):
    """One GRAPH computation on a document's links (scale.graphcompute; docs/querying.md, Graph computations)."""
    from . import graphcompute, pgraph
    if args.graph:
        raise ScaleError("scale graph compute runs on one graph; a computation across several graphs (--graph) is not "
                         "available: run it on each graph")
    if args.public and args.viewer:
        raise ScaleError("give --public or --as, not both")
    if args.date and args.viewer is None and not args.public:
        raise ScaleError("--date is the day a viewer's embargoes are read on: give --public or --as too")
    params = {}
    if args.params:
        text = Path(args.params[1:]).read_text(encoding="utf-8") if args.params.startswith("@") else args.params
        try:
            params = json.loads(text)
        except ValueError:
            raise ScaleError("--params is a JSON object (or @FILE holding one), e.g. "
                             "'{\"sources\": [\"ex:a\"], \"scope\": [[\"HAS_INPUT\", \"forward\"]]}'") from None
    doc = load_doc(args.file)
    viewer = [] if args.public else args.viewer
    prep = graphcompute.prepare(doc, _graph_spec(args, doc), viewer,
                                pgraph.embargo_day(args.date, pgraph.embargo_today(), "--date"))
    res = graphcompute.compute(prep, args.op, params)
    out = graphcompute.summary(res) if args.format == "summary" else res
    args.format = "json"
    _emit(out, args)
    return 0 if res["status"] in ("completed", "interrupted") else 1


def cmd_graph_plot_data(args):
    from . import federation, plotdata
    if args.graph:
        if args.spec_file is not None:
            raise ScaleError("with --graph, give only the plot spec (the graphs are named by --graph)")
        members, spec_path = _federated_members(args), (None if args.suggest else args.file)
    else:
        if args.identity_map:
            raise ScaleError("--identity-map identifies records across graphs: name them with --graph alias=file")
        if not args.file:
            raise ScaleError("give a graph file and a plot spec (or --graph alias=file ... and the spec)")
        members = [federation.load_member("graph", args.file, lambda doc: _graph_spec(args, doc),
                                          recorded=federation.recorded_digests(_repo(args)))]
        if members[0].get("status") in ("unavailable", "unsupported_version"):
            raise ScaleError(members[0].get("error") or f"{args.file}: cannot be read")
        spec_path = args.spec_file
    if args.suggest:
        if spec_path is not None and not args.graph:
            raise ScaleError("--suggest returns plot specs: give no spec with it")
        _emit(plotdata.suggest(members), args)
        return 0
    if spec_path is None:
        raise ScaleError("give a plot spec (YAML or JSON), or --suggest for suggested charts")
    imap = federation.load_identity_map(args.identity_map) if args.identity_map else None
    res = plotdata.plot_data(members, load_doc(spec_path), imap)
    if args.csv:
        Path(args.csv).parent.mkdir(parents=True, exist_ok=True)
        Path(args.csv).write_text(plotdata.to_csv(res), encoding="utf-8")
        print(f"wrote {args.csv}", file=sys.stderr)
    _emit(res, args)
    return 0


def cmd_data_plot_table(args):
    import hashlib
    from . import plotdata
    raw = Path(args.table).read_bytes()
    want, cited = args.sha256, None
    if args.sha256 and args.dataset:
        raise ScaleError("--sha256 checks a file against a digest you hold; --dataset checks it against the Dataset's "
                         "record (and marks the rows records cite): give one")
    if args.dataset:
        if not args.graph_file:
            raise ScaleError("--dataset names a Dataset of a graph: give the graph with --graph-file")
        doc = load_doc(args.graph_file)
        node = next((n for n in doc.get("nodes") or [] if n.get("id") == args.dataset), None)
        if node is None or node.get("label") not in ("Dataset", "TimeSeries"):
            raise ScaleError(f"{args.dataset}: no Dataset (or TimeSeries) of that id in {args.graph_file}")
        want = want or (node.get("props") or {}).get("sha256")
        cited = plotdata.cited_cells(doc, args.dataset)
    res = plotdata.table_data(raw.decode("utf-8-sig"), load_doc(args.spec_file), want, cited,
                              hashlib.sha256(raw).hexdigest())
    if args.csv:
        Path(args.csv).parent.mkdir(parents=True, exist_ok=True)
        Path(args.csv).write_text(plotdata.table_csv(res), encoding="utf-8")
        print(f"wrote {args.csv}", file=sys.stderr)
    _emit(res, args)
    return 0


def cmd_gap_issue(args):
    from .gaps import not_public, render_issue, submit_issue
    gap = load_doc(args.gap)
    closed = not_public(gap)
    if closed:                       # loud, before anything is printed or sent
        print(f"scale: warning: {gap.get('id')} is not for a public tracker ({closed})", file=sys.stderr)
    if args.submit:
        _emit(submit_issue(gap, repo=args.github_repo, dry_run=False), args)
    else:
        print(render_issue(gap))
        print(to_json(submit_issue(gap, repo=args.github_repo, dry_run=True)), file=sys.stderr)


def cmd_gap_list(args):
    rows = []
    for p in list_docs(args.directory, "GAP-*"):
        g = load_doc(p)
        if isinstance(g, dict) and g.get("kind"):
            rows.append({"id": g["id"], "kind": g["kind"], "about": g["about"], "records": g["records"], "action": g["recommended_action"],
                         **({"access": (g["access"] or {}).get("level")} if "access" in g else {})})
    _emit(rows, args)


def cmd_gap_from_query(args):
    from .gaps import UNSTATED_ACCESS, gaps_from_query, write_gaps
    res = json.loads(Path(args.result).read_text(encoding="utf-8"))
    gaps = gaps_from_query(res)
    written = write_gaps(gaps, Path(args.out_dir))
    print(to_json({"gaps": [{"id": g["id"], "kind": g["kind"], "about": g["about"]} for g in gaps], "written": [str(p) for p in written],
                   "access": res["access"] if isinstance(res.get("access"), dict) else UNSTATED_ACCESS}))


def cmd_release_list(args):
    """The releases, oldest first (none until the first is built)."""
    from .releases import list_releases, release_root
    repo = _repo(args)
    out = []
    for r in list_releases(repo):
        m = load_yaml(release_root(repo, r) / "RELEASE.yaml")
        out.append({"release": r, "date": m.get("date"),
                    "schema_version": ((m.get("component_versions") or {}).get("schema") or {}).get("version"),
                    "previous": m.get("previous")})
    _emit(out, args)


def cmd_changelog_show(args):
    """The unreleased entries: the fragments under changelog.d/, newest first, then CHANGELOG.md's ## Unreleased."""
    from . import changelog
    repo = _repo(args)
    bad = changelog.check(repo)
    print(changelog.unreleased(repo), end="")
    for p in bad:
        print(f"problem: {p}", file=sys.stderr)
    return 1 if bad else 0


def cmd_changelog_collect(args):
    """Move the fragments under ## Unreleased in CHANGELOG.md and delete them (a step of preparing a release)."""
    from . import changelog
    res = changelog.collect(_repo(args), dry_run=args.dry_run)
    _emit(res, args)
    return 0 if res["ok"] else 1


def cmd_release_build(args):
    from .releases import build_release
    dest = build_release(_repo(args), args.version, Path(args.out_root) if args.out_root else None,
                         date=args.date, override_version=args.override_version)
    print(f"built {dest}")


def cmd_release_verify(args):
    """Every release (from list_releases), or one id or directory. No release built yet is in order: nothing to
    verify."""
    from .releases import list_releases, release_root, verify_release
    repo = _repo(args)
    if args.target and Path(args.target).is_dir():
        targets = [(Path(args.target), None)]
    else:
        ids = [args.target] if args.target else list_releases(repo)
        targets = [(release_root(repo, r), normalize_release_id(r)) for r in ids]
    res = [verify_release(t, rid) for t, rid in targets]
    _emit(res, args)
    return 0 if all(r["ok"] for r in res) else 1


def cmd_schema_diff(args):
    from .schema_change import check, summary
    res = check(_repo(args), args.base)
    print(to_json(res) if args.json else summary(res))
    return 0


def cmd_schema_bump(args):
    from .schema_change import bump
    _emit(bump(_repo(args), args.base, args.note), args)


def cmd_schema_check(args):
    from .schema_change import check, summary
    res = check(_repo(args), args.base)
    text = summary(res)
    if args.comment:
        Path(args.comment).write_text(text, encoding="utf-8")
    print(to_json(res) if args.json else text)
    return 0 if res["ok"] else 1


def cmd_review_sample(args):
    from .policy import load_policy, sample_records
    pol = load_policy(_repo(args))
    frac = args.fraction if args.fraction is not None else \
        ((pol.get("records") or {}).get("agent_extracted_records") or {}).get("sample_fraction", 0.1)
    doc = load_doc(args.graph)
    flagged = []
    if args.include_flagged:
        from . import pgraph
        rep = pgraph.validate(doc, _graph_spec(args, doc))
        ids = {n["id"] for n in doc.get("nodes", [])}
        nonconf = [v["record"] for c in ((rep.conformance or {}).get("profiles") or {}).values() for v in c["violations"]]
        flagged = sorted({w["record"] for w in rep.warnings} | set(nonconf) & ids)
    sample = sample_records(doc, 1.0 if args.full else frac, args.seed, flagged)
    selection = "all" if args.full else ("sample_and_flagged" if args.include_flagged else "sample")
    # the check to record once a person has made it (graph.checks, a record_check): what the sample fixes, filled in
    check = {"records": [r["id"] for r in sample], "selection": selection,
             **({} if args.full else {"fraction": frac, "seed": args.seed})}
    _emit({"fraction": frac, "seed": args.seed, "sample": sample, "check": check,
           "to_record": "after the check, add checked_by (a Person), checked_on, scope, outcome and the counts "
                        "(fields_checked, fields_wrong, fields_missed) to check, and append it to the graph's checks"}, args)


def cmd_review_values(args):
    """Every numeric value checked against its own as_reported text and the quotes its record cites, with a review
    sheet for the person who checks the curation (tools/valuecheck.py)."""
    from .valuecheck import check_document, review_sheet
    doc = load_doc(args.graph)
    res = check_document(doc)
    title = f"Value review sheet: {((doc.get('graph') or {}).get('title')) or Path(args.graph).name}"
    summary = {k: v for k, v in res.items() if k != "rows"}
    data = {**summary, "rows": res["rows"] if args.all else [r for r in res["rows"] if r["outcome"] != "ok"]}
    sci = None
    if args.checks or args.key or args.template:
        from .valuecheck import checks_template, load_checks, scientific_review, scientific_sheet
        try:
            checks = load_checks(args.checks) if args.checks else []
        except (OSError, ValueError) as e:
            raise SystemExit(f"cannot read --checks: {e}")
        sci = scientific_review(res, checks, args.key)
        data = {**data, "scientific_review": sci}
        if args.template:
            Path(args.template).write_text(to_json(checks_template(sci)) + "\n", encoding="utf-8")
    sheet = review_sheet(res, title, all_values=args.all) + ("\n" + scientific_sheet(sci) if sci else "")
    _emit(data, args, sheet)
    if args.strict and (res["counts"]["flag"] or (sci and sci["counts"]["reviewed"] != sci["key_values"])):
        raise SystemExit(1)


def cmd_trace_ai(args):
    """The TRACE-AI checklist read on a document's records (docs/trace-ai.md)."""
    from .traceai import assess, load_crosswalk, render_markdown
    doc = load_doc(args.graph)
    rep = assess(doc, _graph_spec(args, doc), load_crosswalk(_repo(args)), args.source)
    _emit(rep, args, markdown=render_markdown(rep))


def cmd_graph_recipe(args):
    """A preparation read as a recipe: its stages and steps in order and a summary read from them (tools/recipes.py)."""
    from .recipes import recipe, render_markdown
    doc = load_doc(args.graph)
    res = recipe(doc, _graph_spec(args, doc), args.preparation)
    _emit(res, args, markdown=render_markdown(res))


def cmd_check(args):
    from .devcheck import run_checks
    return 0 if run_checks(_repo(args), fast=args.fast) else 1


def cmd_mcp(args):
    from .mcp_server import main as serve
    serve(workspace=args.workspace)


def cmd_call(args):
    """The universal entry point: ``scale call <tool> '<json>'`` — JSON in, JSON out."""
    from .api import ScaleToolkit
    if not args.tool:
        print(to_json({"usage": "scale call <tool> '<json arguments>'   (use - to read arguments from stdin)",
                       "tools": ScaleToolkit.schemas()}))
        return 0
    raw = sys.stdin.read() if args.arguments == "-" else (args.arguments or "{}")
    try:
        arguments = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(to_json({"error": f"arguments are not valid JSON: {exc}"}))
        return 1
    if not isinstance(arguments, dict):
        print(to_json({"error": "arguments must be a JSON object"}))
        return 1
    from .egress import EgressGate
    tk = ScaleToolkit(workspace=args.workspace, repo=getattr(args, "repo", None), egress=EgressGate.from_env(),
                       compact=True)
    result = tk.call(args.tool, arguments)
    print(json.dumps(result, ensure_ascii=False, indent=None if args.compact else 2, default=str))
    return 1 if isinstance(result, dict) and "error" in result else 0


def cmd_ask(args):
    """scale ask: the answer (Markdown) or the whole record of the loop (JSON). A non-public graph needs the egress
    policy's approval for the model's endpoint (docs/private-data.md)."""
    from . import ask
    from .api import ScaleToolkit
    if args.depth == "deep":
        print("scale ask: deep is the query-graph skill's tool loop, not this fixed loop; answer with the query-graph "
              "skill (skills/query-graph/SKILL.md), or in the graph explorer with the slider at Deep", file=sys.stderr)
        return 2
    tk = ScaleToolkit(workspace=Path.cwd(), repo=_repo(args))
    out = ask.ask(str(Path(args.graph).resolve()), args.question, args.model, depth=args.depth,
                  max_revisions=args.max_revisions, toolkit=tk)
    text = out["answer"] if args.format == "markdown" else json.dumps(out, ensure_ascii=False, indent=1, default=str)
    if args.out:
        Path(args.out).write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0 if out["answer_kind"] != "unanswered" else 1


def cmd_serve(args):
    if args.install or args.uninstall:
        from . import autostart
        if args.graph:
            raise ScaleError("--install registers a server without --graph: the explorer gives it the graph it opens")
        print(to_json(autostart.install(args.port, args.workspace, args.allow_origin or ()) if args.install
                      else autostart.uninstall()))
        return
    from .http_server import serve
    serve(args.host, args.port, workspace=args.workspace, graphs=args.graph or (), origins=args.allow_origin or ())


def cmd_tools(args):
    from .api import ScaleToolkit
    if args.format == "openapi":
        data = ScaleToolkit.openapi()
    elif args.format == "mcp":
        data = [{"name": t["name"], "description": t["description"], "inputSchema": t["parameters"]} for t in ScaleToolkit.schemas()]
    else:
        data = ScaleToolkit.schemas()
    args.format = "json"
    _emit(data, args)


def cmd_skills_install(args):
    import shutil
    from .releases import list_releases, release_root, skill_files, skill_folder
    repo = _repo(args)
    main = list_releases(repo)
    rid = normalize_release_id(args.release) if args.release else (main[-1] if main else None)
    # no release built yet: the skills of the head (the repository or the installed package)
    rel = release_root(repo, rid) if rid else repo
    rid = rid or "head (no release built yet)"
    target = Path(args.target).expanduser()
    installed, files = [], {}
    for skill in skill_files(rel):
        dest = target / f"scale-{skill.parent.name}"
        if dest.exists() and not args.force:
            raise ScaleError(f"{dest} exists; use --force to overwrite")
        for f in skill_folder(skill):          # the whole folder: SKILL.md and the references it points to
            out = dest / f.relative_to(skill.parent)
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, out)
            files.setdefault(dest.name, []).append(out.relative_to(dest).as_posix())
        installed.append(str(dest / "SKILL.md"))
    print(to_json({"release": rid, "installed": installed, "files": files}))


def _project(args) -> dict:
    repo = _repo(args)
    for base in (Path.cwd(), repo):
        p = base / ".github" / "scale-project.yml"
        if p.exists():
            return load_yaml(p) or {}
    return {}


def _slug(args) -> str:
    slug = getattr(args, "github_repo", None) or _project(args).get("github_repo")
    if not slug:
        raise ScaleError("no GitHub repository: pass --github-repo owner/name or set github_repo in .github/scale-project.yml")
    return slug


def cmd_triage_ingest(args):
    from . import intake
    slug, out = _slug(args), Path(args.out)
    since = args.since
    if since == "auto":
        st = None if args.from_file else intake.last_state(slug)
        since = st["since"] if st else None
    raw = json.loads(Path(args.from_file).read_text(encoding="utf-8")) if args.from_file else \
        intake.fetch_github(slug, since, discussions=_project(args).get("triage", {}).get("include_discussions", True))
    queue = intake.ingest(raw, intake.Vocabulary.from_repo(_repo(args)))
    queue.update({"github_repo": slug, "since": since})
    write_json(out / "raw.json", raw)
    write_json(out / "queue.json", queue)
    print(to_json({"queue": str(out / "queue.json"), "items": len(queue["items"]), "topics": len(queue["clusters"]),
                   "by_category": {k: v for k, v in queue["summary"].items() if v}}))


def cmd_triage_propose(args):
    from . import intake
    qdir = Path(args.dir)
    queue = load_doc(qdir / "queue.json")
    if args.agent_command:
        import shlex
        import subprocess as sp_
        target = qdir / "agent-proposals.json"
        proc = sp_.run([*shlex.split(args.agent_command), str(qdir / "queue.json"), str(target)], capture_output=True, text=True)
        if proc.returncode != 0 or not target.exists():
            print(to_json({"warning": "agent command failed; using rule-based proposals", "stderr": proc.stderr[-500:]}), file=sys.stderr)
        else:
            args.proposals = str(target)
    external = load_doc(args.proposals) if args.proposals else None
    if isinstance(external, dict):
        external = external.get("proposals", [])
    proposals, rejected = intake.merge_proposals(queue, external)
    write_json(qdir / "proposals.json", {"proposals": proposals, "rejected": rejected})
    digest = intake.render_digest(queue, proposals, queue.get("github_repo", ""), queue.get("since"), rejected)
    (qdir / "digest.md").write_text(digest, encoding="utf-8")
    print(to_json({"digest": str(qdir / "digest.md"), "proposals": len(proposals), "rejected": rejected,
                   "decisions_needed": sum(1 for p in proposals if p.get("decision_needed"))}))
    return 1 if rejected and args.strict else 0


def cmd_triage_publish(args):
    from . import intake
    qdir = Path(args.dir)
    queue = load_doc(qdir / "queue.json")
    if not queue["items"]:
        print(to_json({"published": False, "reason": "no new feedback"}))
        return 0
    print(to_json(intake.publish_digest(queue.get("github_repo") or _slug(args), (qdir / "digest.md").read_text(encoding="utf-8"),
                                        queue, dry_run=not args.publish)))


def cmd_catalogue(args):
    from .intake import catalogue_markdown
    md = catalogue_markdown(load_doc(args.graph), _slug(args))
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(md, encoding="utf-8")
    print(f"wrote {args.out}")


def cmd_thread(args):
    """An issue or pull request with everything said on it, line comments of reviews included (read-only)."""
    from .thread import fetch, markdown
    t = fetch(args.number, _slug(args))
    _emit(t, args, markdown(t))


def cmd_suggest(args):
    from .intake import suggest_url
    print(suggest_url(_slug(args), args.record, args.text or "", args.title))


FMT_TARGETS = ["core", "domain", "governance", "tools/tests/fixtures", "docs/decisions"]


def _verbatim(p: Path, root: Path) -> bool:
    """Files under a directory holding a `.scale-verbatim` marker are adopted as-is (never reformatted).
    The search stops at the root, so a marker outside the repository never hides it."""
    for d in p.parents:
        if (d / ".scale-verbatim").exists():
            return True
        if d == root:
            return False
    return False


def _json_docs(root: Path, targets: list[str]) -> list[Path]:
    """JSON documents under the targets, minus what ``layout.is_excluded`` names and adopted verbatim
    files. A missing target is an error.

    Exclusions are tested on the path relative to every repository that holds the file (and to
    ``root`` when it does), not relative to the working directory: ``scale fmt v0.1.0`` run inside
    ``releases/`` must still leave the release alone. Outside any repository only the file
    name is tested."""
    root = root.resolve()
    out = []
    for t in targets:
        p = (root / t if not Path(t).is_absolute() else Path(t)).resolve()
        if not p.exists():
            raise ScaleError(f"fmt target {t} does not exist under {root}")
        out += [p] if p.is_file() else sorted(p.rglob("*.json"))

    roots: dict[Path, list[Path]] = {}

    def enclosing(d: Path) -> list[Path]:
        """``root`` (if it holds d) and every repository root at or above d, outermost last."""
        if d not in roots:
            roots[d] = ([root] if d.is_relative_to(root) else []) + [a for a in [d, *d.parents] if layout.is_root(a)]
        return roots[d]

    def keep(p: Path) -> bool:
        rs = enclosing(p.parent)
        if not rs:
            return not layout.is_excluded(Path(p.name)) and not _verbatim(p, root)
        return not any(layout.is_excluded(p.relative_to(r)) for r in rs) and not _verbatim(p, max(rs, key=lambda r: len(p.relative_to(r).parts)))
    return [p for p in out if keep(p)]


def cmd_fmt(args):
    from .style import fmt_file
    root = _repo(args) if not args.paths else Path.cwd()
    msgs = [m for p in _json_docs(root, args.paths or FMT_TARGETS) if (m := fmt_file(p, check=args.check))]
    print("\n".join(msgs) if msgs else "all JSON documents canonical")
    return 1 if (msgs and args.check) else 0


def cmd_lint(args):
    from . import pgraph
    from .style import fmt_file, lint_yaml_file, machine_yaml_docs, naming_problems, yaml_files
    root = _repo(args)
    problems = [p for f in yaml_files(root) for p in lint_yaml_file(f)]
    for name, man in layout.graph_manifests(root, experimental=True).items():
        problems += [f"naming: {name}: {p}" for p in naming_problems(pgraph.load_spec(man))]
    problems += [f"{p}: machine-written document stored as YAML; convert to canonical JSON" for p in machine_yaml_docs(root)]
    problems += [m for p in _json_docs(root, FMT_TARGETS) if (m := fmt_file(p, check=True))]
    print("\n".join(problems) if problems else "lint clean: YAML block style, naming rules, canonical JSON")
    return 1 if problems else 0


def cmd_links(args):
    from .style import broken_links
    problems = broken_links(_repo(args))
    print("\n".join(problems) if problems else "every relative Markdown link resolves")
    return 1 if problems else 0


def inventory_markdown(inv: dict) -> str:
    """Render docs/implementation-status.md from the machine-readable inventory."""
    L = ["# Implementation-status inventory", "",
         "This page distinguishes **functioning** capabilities (executable and covered by the cited tests), **mocked** ones "
         "(the interface and checks run, but a component is simulated or supplied by hand) and **planned** ones (described in "
         "the docs, not implemented).",
         "It is generated from [`implementation-status.yaml`](implementation-status.yaml) by `scale status --format markdown`; "
         "`test_inventory_references_real_tests` checks that every functioning entry cites tests that exist.", "",
         f"Release **{inv['release']}** · tool **{inv['tool_version']}** · environment used for the included tests: Python 3.13 "
         "and 3.10 on macOS; CI on Python 3.10–3.13 (Ubuntu).", ""]
    for status in ("functioning", "mocked", "planned"):
        L += [f"## {status.capitalize()}", "", "| capability | where | tests / notes |", "|---|---|---|"]
        for c in inv["capabilities"]:
            if c["status"] != status:
                continue
            cell = ", ".join(f"`{t}`" for t in c.get("tests") or [])
            if c.get("notes"):
                cell = f"{cell}<br>{c['notes']}" if cell else c["notes"]
            L.append(f"| {c['name']} | {'`' + c['where'] + '`' if c.get('where') else ''} | {cell} |")
        L.append("")
    return "\n".join(L)


def cmd_status(args):
    repo = _repo(args)
    inv = load_yaml(repo / layout.IMPLEMENTATION_STATUS)
    if args.format == "json":
        _emit(inv, args)
        return
    if args.format == "markdown":
        text = inventory_markdown(inv)
        if args.out:                     # written as generated, so the page test compares byte for byte
            Path(args.out).write_text(text, encoding="utf-8")
            print(f"wrote {args.out}")
        else:
            print(text, end="")
        return
    for sec in inv["capabilities"]:
        print(f"[{sec['status']:>10}] {sec['name']}")


def cmd_domains_list(args):
    from .domains import list_domains
    rows = list_domains(_repo(args))
    if args.format == "json":
        _emit(rows, args)
        return
    for r in rows:
        print(f"{r['domain']:<20} {r['status'] or '?':<13} {r['version'] or '?':<8} {r['team'] or '?':<44} "
              f"stewards: {', '.join(r['stewards']) or 'none'}{'; founding: true' if r['founding'] else ''}")


def cmd_domains_check(args):
    from .domains import check
    res = check(_repo(args), args.names or None, examples=not args.no_examples)
    if args.json:
        print(to_json(res))
    else:
        doms = ", ".join(f"{d['domain']} {d['version']} ({d['status']})" for d in res["domains"])
        print(f"core {res['core']['name']} {res['core']['version']}; domains: {doms or 'none'}")
        for e in res["errors"]:
            print(f"error   {e['where']}: {e['message']}")
        for w in res["warnings"]:
            print(f"warning {w['where']}: {w['message']}")
        print("domain and core manifests are complete, compatible and redeclare no identifier" if res["ok"]
              else f"{len(res['errors'])} error(s)")
    return 0 if res["ok"] else 1


def cmd_domains_cq(args):
    from .competency import run, text
    res = run(_repo(args), args.names or None)
    print(to_json(res) if args.json else text(res))
    return 0 if res["ok"] else 1


def cmd_ci_spec_changes(args):
    from .ci import spec_changes, spec_changes_text
    res = spec_changes(_repo(args), args.base, args.head)
    print(to_json(res) if args.json else spec_changes_text(res))
    return 0 if res["ok"] else 1


def cmd_data_matrix(args):
    from . import designmatrix, federation
    if not args.graph:
        raise ScaleError("name the graphs with --graph alias=file (one or more)")
    imap = federation.load_identity_map(args.identity_map) if args.identity_map else None
    csv_text, manifest = designmatrix.build(_federated_members(args), load_doc(args.plan), load_doc(args.contract), imap)
    print(to_json(designmatrix.write(args.out, csv_text, manifest)))
    return 0


def cmd_kg_update(args):
    from .kg import update, update_text
    res = update(_repo(args), Path(args.data), args.domain, args.to, dry_run=args.dry_run, reindex=not args.no_index)
    if args.out:
        Path(args.out).write_text(to_json(res) + "\n", encoding="utf-8")
    print(update_text(res))
    return 0 if res["ok"] else 1


def _rights(args, doc_path):
    from . import rights
    rf = Path(args.rights) if args.rights else rights.rights_file(doc_path)
    if rf is None:
        raise ScaleError(f"no {rights.RIGHTS_FILE} for {doc_path}: pass --rights")
    return rights.load_rights(rf)


def cmd_evidence_cap(args):
    from . import rights
    from .util import write_canonical
    doc = load_doc(args.file)
    capped, rep = rights.cap(doc, _rights(args, args.file), rights.read_texts(args.texts, None, doc))
    if args.output:
        write_canonical(Path(args.output), capped)
        rep["written"] = args.output
    print(to_json(rep))
    return 0


def cmd_evidence_rehydrate(args):
    from . import rights
    from .util import write_canonical
    doc = load_doc(args.file)
    texts = rights.read_texts(args.texts, args.source_text, doc)
    if not texts:
        raise ScaleError("no source text: give --texts DIR (<source id's last segment>.txt) or --source-text ID=FILE")
    full, rep = rights.rehydrate(doc, texts)
    if args.output:
        write_canonical(Path(args.output), full)
        rep["written"] = args.output
    print(to_json(rep))
    return 0 if rep["ok"] else 1


def cmd_evidence_report(args):
    from . import rights
    if args.all:
        res = rights.copyright_check(_repo(args))
        print(to_json(res))
        return 0 if res["ok"] else 1
    if not args.file:
        raise ScaleError("give a document (with --rights, or a rights.yaml in its folder or above) or --all")
    res = rights.report(load_doc(args.file), _rights(args, args.file))
    print(to_json(res))
    return 0 if res["ok"] and not res["unlisted"] else 1


def cmd_evidence_gap_report(args):
    """Check a gap report (JSON) against the copyright cap and its sources' rights; write it as Markdown only when
    it passes (the find-gaps workflow of the data repository posts that Markdown as an issue)."""
    from . import rights
    if args.rights:
        rf = Path(args.rights)
    elif args.corpus:
        c = Path(args.corpus)
        rf = rights.rights_file(c / "_" if c.is_dir() else c, Path.cwd())
    else:
        raise ScaleError("give --rights R or --corpus PATH (its nearest rights.yaml in its folder or above)")
    if rf is None:
        raise ScaleError(f"no {rights.RIGHTS_FILE} for {args.corpus}: every quoted source needs a rights entry; pass --rights")
    res = rights.gap_report(load_doc(args.file), rights.load_rights(rf))
    md = res.pop("markdown")
    res["rights"] = str(rf)
    if md is not None and args.output:
        Path(args.output).write_text(md)
        res["written"] = args.output
    print(to_json(res))
    return 0 if res["ok"] else 1


def cmd_evidence_access(args):
    from . import rights
    repo = _repo(args)
    docs = [Path(f).resolve() for f in args.files] if args.files else rights.committed_documents(repo)
    problems = rights.access_problems(repo, docs)
    print(to_json({"documents": len(docs), "problems": problems, "ok": not problems}))
    return 0 if not problems else 1


def cmd_guard_install(args):
    from . import guard
    res = guard.install(guard.toplevel(args.path), force=args.force)
    print(to_json(res))
    return 0


def cmd_guard_check(args):
    from . import guard
    repo = guard.toplevel(args.path)
    if sum(bool(x) for x in (args.staged, args.all, args.push)) != 1:
        raise ScaleError("give one of --staged, --all [--rev REV] or --push REMOTE [RANGE]")
    if args.staged:
        res = guard.check_staged(repo)
    elif args.all:
        res = guard.check_all(repo, args.rev)
    else:
        remote, *rng = args.push
        if len(rng) > 1:
            raise ScaleError("--push takes a remote and, optionally, one revision range")
        lines = None if rng else guard.parse_push_lines(sys.stdin.read())
        res = guard.check_push(repo, remote, args.url, lines, rng[0] if rng else None)
    if args.json:
        print(to_json(res))
    else:
        print(guard.report_text(res), file=sys.stderr if not res["ok"] else sys.stdout)
    return 0 if res["ok"] else 1


def cmd_data_init(args):
    from . import datarepo
    print(to_json(datarepo.init(args.directory, access=args.access, project=args.project,
                                institutions=args.institution, title=args.title, contributor=args.contributor)))
    return 0


def cmd_data_new(args):
    from . import datarepo
    print(to_json(datarepo.new_document(args.doc, project=args.project, contributor=args.contributor,
                                        access=args.access, title=args.title, repo=_repo(args))))
    return 0


def cmd_add_source(args):
    from . import addsource
    opts = {k: getattr(args, k) for k in ("kind", "dry_run", "sheet", "header_row", "recorded_at", "origin", "template",
                                         "namespace", "from_source", "locator", "doi", "email", "source_kind", "merge",
                                         "range", "data_rights")}
    opts["bind"] = _pairs(args.bind, "--bind")
    opts["confirm"] = list(args.confirm or [])
    sources = list(args.source or [])
    if len(sources) > 1:                           # several sources into one graph, each on its own (addsource.add_many)
        if args.finish:
            raise ScaleError("--finish FOLDER takes no source")
        res = addsource.add_many(sources, args.into, repo=_repo(args), **opts)
        _emit(res, args, None) if args.format == "json" else print(addsource.text_report_many(res))
        return 1 if res["status"] != "added" else 0
    res = addsource.add(sources[0] if sources else None, args.into, repo=_repo(args), finish_folder=args.finish, **opts)
    _emit(res, args, None) if args.format == "json" else print(addsource.text_report(res))
    return 1 if res["status"] in ("questions", "invalid") else 0


# ---------------------------------------------------------------- parser

def cmd_data_add(args):
    from . import dataingest
    res = dataingest.add(args.file, args.map, args.into, repo=_repo(args), dry_run=args.dry_run)
    if args.format == "json":
        _emit(res, args)
        return
    what = "would add" if args.dry_run else "added"
    print(f"{args.into}: {what} {len(res['added'])} records and links from {args.file} (dataset {res['dataset']}, sha256 "
          f"{res['sha256']}): {res['records']} records, {res['results']} results; {len(res['unchanged'])} already there"
          + ("; written" if res.get("written") else "; nothing written" if not args.dry_run else ""))
    if res.get("input"):
        x = res["input"]
        print(f"  read {x['format']}" + (f" sheet {x['sheet']!r}" if x.get("sheet") else "")
              + f", header row {x['header_row']}, cells {x['cells']}"
              + (f"; {x['rows_ignored_after_a_blank_row']} rows after a blank row not read"
                 if x.get("rows_ignored_after_a_blank_row") else "")
              + (f"; the original file is {x['file_dataset']} (sha256 {x['file_sha256']})" if x.get("file_dataset") else ""))
    if res.get("created"):
        print(f"  created {len(res['created'])} reference records: {', '.join(res['created'][:12])}"
              + (" ..." if len(res["created"]) > 12 else ""))
    for h, rid in (res.get("reused") or {}).items():
        print(f"  reference {h}: the document's {rid}")
    v = res["validation"]
    print(f"  structure: {'valid' if v['valid'] else 'INVALID'} ({v['errors']} errors), {v['new_warnings']} new warnings "
          "(scientific comparability and plausibility, kept as recorded)")
    for w in res["warnings"][:20]:
        print(f"    {w['record']}: {w['message']}")
    for ref, c in res["checklist"].items():
        print(f"  checklist {ref}: {c['violations']} must items missing on the imported records")
        for x in c["first"][:5]:
            print(f"    {x['record']}: {x['message']}")
    if args.dry_run:
        print(to_json({"nodes": res["nodes"], "links": res["links"]}))


def _pairs(items: list[str] | None, flag: str) -> dict[str, str]:
    out = {}
    for pair in items or []:
        k, _, v = pair.partition("=")
        if not k or not v:
            raise ScaleError(f"{flag} expects <name>=<value>, got {pair!r}")
        out[k] = v
    return out


def cmd_data_match(args):
    from . import datamatch
    templates = datamatch.load_templates(_repo(args))
    if args.list:
        if args.format == "json":
            _emit({"templates": datamatch.describe(templates)}, args)
            return
        for t in datamatch.describe(templates):
            print(f"{t['id']}: {t['title']}")
            print("  roles (* required): " + ", ".join(f"{r}{'*' if x['required'] else ''}"
                                                      + (f" ({x['quantity']})" if x.get("quantity") else "")
                                                      for r, x in t["roles"].items()))
            if t.get("example"):
                print(f"  example: domain/{t['example']}")
        return
    if not args.file:
        raise ScaleError("scale data match FILE (or --list)")
    from . import pgraph
    spec = pgraph.load_spec(_repo(args) / layout.DOMAIN / layout.DOMAIN_GRAPH_MANIFEST)
    options = {k: getattr(args, k) for k in ("delimiter", "encoding", "decimal", "range") if getattr(args, k, None)}
    res = datamatch.match(Path(args.file).read_bytes(), Path(args.file).name, templates, spec, sheet=args.sheet,
                          header_row=args.header_row, template=args.template, bind=_pairs(args.bind, "--bind"),
                          namespace=args.namespace, origin=args.origin, recorded_at=args.recorded_at, top=args.top,
                          options=options)
    best = res["candidates"][0] if res["candidates"] else None
    if args.save:
        if best is None:
            raise ScaleError(f"{args.file}: no built-in mapping fits; nothing saved")
        dest = Path(args.save)
        if dest.exists() and not args.force:
            raise ScaleError(f"{dest} exists; give --force to replace it")
        datamatch.save(dest, best["mapping_yaml"])
    if args.format == "json":
        _emit(res, args)
    else:
        for r in res["reading"]:
            where = f"sheet {r['sheet']!r}: " if r.get("sheet") else ""
            if r.get("error"):
                print(f"{args.file}: {where}{r['error']}")
                continue
            print(f"{args.file}: {where}{r['rows']} rows, cells {r.get('cells')}, read as {r['recipe']}")
        if best is None:
            print("no built-in mapping fits (scale data match --list shows them)")
        for k, c in enumerate(res["candidates"]):
            print(f"\n{'best' if k == 0 else 'also'}: {c['template']} (score {c['score']}"
                  + (f", sheet {c['sheet']!r}" if c.get("sheet") else "") + ")"
                  + ("" if c["complete"] else " INCOMPLETE"))
            if k:
                continue
            for role, b in c["bindings"].items():
                unit = (f", unit {b['unit']!r}" + (" (header)" if b.get("unit_from_header") else " (assumed)")
                        if "unit" in b else "")
                print(f"  {role} <- {b['column']!r} ({'bound by you' if b['by'] == 'you' else 'score ' + str(b['score'])}"
                      f"{unit})")
            for role, cols in c["melt"].items():
                print(f"  {role} <- " + ", ".join(f"{x['column']!r} ({x.get('target') or x['id']})" for x in cols))
            for u in c["uncertain"]:
                what = u.get("column") or u.get("role")
                print(f"  UNCERTAIN {what + ': ' if what else ''}{u['why']}"
                      + (" [" + ", ".join(f"{x['column']} {x['score']}" for x in u.get("candidates") or []) + "]"
                         if u.get("candidates") else ""))
            for x in c["confirm"]:
                print(f"  CONFIRM {x}")
            if c["unmapped_columns"]:
                print(f"  not mapped: {', '.join(c['unmapped_columns'])}")
            for p in c["problems"]:
                print(f"  PROBLEM {p}")
        if args.save and best is not None:
            print(f"\nwrote {args.save} ({best['template']}); next: scale data add {args.file} --map {args.save} "
                  "--into <document.json> --dry-run")
        elif best is not None:
            print("\nsave the mapping with --save <name>.map.yaml (or read it with --format json: mapping_yaml)")


def cmd_data_verify(args):
    from . import datatable
    files = {}
    for pair in args.file or []:
        did, _, path = pair.partition("=")
        if not path:
            raise ScaleError(f"--file expects <dataset id>=<path>, got {pair!r}")
        files[did] = path
    res = datatable.verify(load_doc(args.doc), files, Path(args.doc).resolve().parent)
    if args.format == "json":
        _emit(res, args)
    else:
        print(f"{args.doc}: {res['status'].upper()}")
        for d in res["datasets"]:
            extra = (f", {d['matched']}/{d['checked']} cells hold the recorded values" if "checked" in d else "")
            print(f"  {d['dataset']}: {d['status']} ({d['cells']} cited cells{extra})"
                  + (f": {d['reason']}" if d.get("reason") else ""))
            for p in (d.get("problems") or [])[:30]:
                print(f"    {p}")
    if res["status"] == "failed" or (args.require_all and res["status"] != "verified"):
        raise SystemExit(1)


def cmd_site_build(args):
    from . import site
    print(json.dumps(site.build(_repo(args), Path(args.out)), indent=1))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="scale", description="SCALE — Shared Concepts, Attributes, and Links with Evidence")
    p.add_argument("--version", action="version", version=f"scale {__version__}")
    p.add_argument("--repo", help="path to a SCALE repository checkout (default: discover)")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_, parent=sub):
        sp = parent.add_parser(name, help=help_)
        sp.set_defaults(fn=fn)
        return sp

    WS_HELP = "the agent tools' working directory (default: $SCALE_WORKSPACE, else ~/.scale/workspace)"

    def out_opts(sp, fmt=("json",)):
        sp.add_argument("--out", help="write output to a file")
        sp.add_argument("--format", choices=list(fmt), default=fmt[0])

    gr = sub.add_parser("graph", help="scale-catal property graphs in node-link JSON").add_subparsers(dest="sub", required=True)
    sp = add("validate", cmd_graph_validate, "validate node-link documents against the scale-catal schema", gr)
    sp.add_argument("files", nargs="+"); sp.add_argument("--spec", help="a schema manifest, e.g. domain/graph/scale-catal.yaml (default: the catalysis manifest)")
    sp.add_argument("--source-text", action="append", help="<source-id>=<file> for verbatim quote checks")
    sp.add_argument("-v", "--verbose", action="store_true"); out_opts(sp, ("text", "json"))
    sp = add("stats", cmd_graph_stats, "count labels, edge types, properties and units in use, and link patterns", gr)
    sp.add_argument("file")
    sp.add_argument("--label", action="append", help="keep properties, units and link patterns of this label or edge type "
                    "only (repeatable)")
    sp.add_argument("--property", action="append", help="keep properties and units of this property only (repeatable)")
    out_opts(sp)
    sp = add("ground", cmd_graph_ground, "find the records and schema concepts a name stands for (candidates with the "
             "rule that matched each and their links; ambiguity said, never resolved)", gr)
    sp.add_argument("file"); sp.add_argument("mention", help="a name, a formula (its case read: CO is not Co) or an id")
    sp.add_argument("--label", help="only records of this label and the labels that are it")
    sp.add_argument("--element", action="store_true", help="the mention is an element: every record whose formula holds "
                    "it, or whose name names it (chromium in any compound)")
    sp.add_argument("--limit", type=int, default=20); sp.add_argument("--spec"); out_opts(sp)
    sp = add("retrieve", cmd_graph_retrieve, "find the records an answer is about by several routes (plans and evidence "
             "searches) and reconcile them by code: what each route found, what only one found, and whether the answer "
             "may be read as complete", gr)
    sp.add_argument("file"); sp.add_argument("request", help="a YAML or JSON file: {routes, combine, intent}")
    sp.add_argument("--spec"); out_opts(sp)
    sp = add("check-answer", cmd_graph_check_answer, "check an answer's typed claims (values, relations, counts, absences, "
             "interpretations, each cited) against a graph: structural checks, never a proof of a sentence", gr)
    sp.add_argument("file"); sp.add_argument("claims", help="a JSON or YAML list of claims"); sp.add_argument("--spec")
    sp.add_argument("--answer", help="the answer's text (Markdown): the numbers and record ids it states that no claim "
                    "backs are listed")
    out_opts(sp)
    sp = add("render-answer", cmd_graph_render_answer, "write an answer from its typed claims (each fact once: a values "
             "table with citations, relations, counts, the authors' readings, what is missing, own computations)", gr)
    sp.add_argument("file"); sp.add_argument("claims"); sp.add_argument("--lead", required=True)
    sp.add_argument("--limits"); sp.add_argument("--spec")
    sp.add_argument("--style", choices=["table", "cited"], default="table",
                    help="table (default): the values as one table; cited: prose bullets and numbered sources, as scale ask writes")
    sp.add_argument("--out", help="write the answer here (the check is printed either way)")
    sp = add("pattern", cmd_graph_pattern, "list the reusable query patterns, or compile one to a plan", gr)
    sp.add_argument("name", nargs="?"); sp.add_argument("--params", help="the pattern's parameters as JSON"); out_opts(sp)
    sp = add("profile", cmd_graph_profile, "what a set of records holds: every property in use, how many fill it, its "
             "statuses, units, sub-fields and examples, the evidence and links (a label, an edge type, or a plan's variable)", gr)
    sp.add_argument("file"); sp.add_argument("--label"); sp.add_argument("--edge")
    sp.add_argument("--plan"); sp.add_argument("--var"); sp.add_argument("--spec"); out_opts(sp)
    sp = add("explain", cmd_graph_explain, "diagnose a query plan on a graph: what each step can reach, units and values "
             "in use, ids, typos, with suggested repairs (never applied), and the rows each stage kept", gr)
    sp.add_argument("file"); sp.add_argument("plan"); sp.add_argument("--spec"); out_opts(sp)
    def viewer_opts(sp):
        sp.add_argument("--as", dest="viewer", action="append", metavar="ID",
                        help="viewer: an institution, person or project id (repeatable)")
        sp.add_argument("--public", action="store_true", help="filter for the public (no memberships)")
        sp.add_argument("--date", help="date for embargo checks, YYYY-MM-DD (default: today, the earlier of the "
                        "local and the UTC date; never later than today)")
    sp = add("filter", cmd_graph_filter, "keep only what a viewer may see under each record's stewardship", gr)
    sp.add_argument("file"); sp.add_argument("--out"); viewer_opts(sp)
    sp = add("migrate", cmd_graph_migrate, "move a scale-catal document along the schema's version steps to the current version (ids kept)", gr)
    sp.add_argument("file"); sp.add_argument("dest", help="where to write the migrated document"); sp.add_argument("--spec")
    out_opts(sp)
    sp = add("upgrade", cmd_graph_upgrade, "on demand: what a newer schema version means for a graph, step by step "
             "(a markdown report and a JSON re-reading worklist); --write upgrades it mechanically (ids kept)", gr)
    sp.add_argument("graph", help="a graph file, or a folder of parts (rewritten in place with --write)")
    sp.add_argument("--to", help="the version to upgrade to (default: the current schema)")
    sp.add_argument("--report-dir", default=".", help="where to write upgrade-<graph>-<from>-to-<to>.md and .json "
                    "(default: the current directory)")
    sp.add_argument("--enrich", action="append", metavar="LABEL.PROPERTY", help="add to the worklist the records that "
                    "could record this new property (repeatable; the report lists what is available)")
    sp.add_argument("--write", action="store_true", help="write the upgraded graph in place of the input")
    sp.add_argument("--write-to", help="write the upgraded graph here instead")
    sp.add_argument("--spec")
    sp = add("split", cmd_graph_split, "keep a graph as one part per source: write header.json, shared.json "
             "and sources/<slug>.json in the folder from a document (a folder of the older parts/ layout keeps it)", gr)
    sp.add_argument("file"); sp.add_argument("--out", required=True, help="the graph's folder (the parts are written in it)")
    sp.add_argument("--sources", help="keep only these sources: slugs separated by commas, or @FILE (one per line); the "
                    "shared records they reach stay, with only their evidence")
    sp = add("contribute", cmd_graph_contribute, "add a one-source graph to a graph kept as parts (catal-commons): "
             "refused when its source is there already; its ids moved to the folder's namespace, its quotes capped "
             "under the folder's rights", gr)
    sp.add_argument("file"); sp.add_argument("--to", default="graphs/catal-commons", help="the parts folder")
    sp.add_argument("--rights", help="the source's rights file (default: rights.yaml beside the graph)")
    sp.add_argument("--write", action="store_true", help="write the files (default: report what would change)")
    sp.add_argument("--by", metavar="LOGIN", help="credit the contribution to this GitHub login (contributors/<slug>.yaml)")
    sp = add("build", cmd_graph_build, "build a graph kept as parts (FOLDER/header.json, or FOLDER/parts/) into one "
             "document, sorted by id", gr)
    sp.add_argument("folder"); sp.add_argument("--out", help="the built graph (default: the folder's one *.graph.json, else <folder>.graph.json)")
    sp.add_argument("--check", action="store_true", help="write nothing; exit 1 unless the parts build and a built copy, "
                    "if there is one, is current")
    sp = add("export", cmd_graph_export, "export: Neo4j/APOC JSON lines, or a knowledge-graph bundle (--to kg-bundle)", gr)
    sp.add_argument("file"); sp.add_argument("--out"); viewer_opts(sp)
    sp.add_argument("--to", choices=["neo4j", "kg-bundle"], default="neo4j"); sp.add_argument("--spec")
    sp.add_argument("--bundle-id"); sp.add_argument("--version", help="the bundle's version (default 1.0.0; with --previous, "
                                                                      "required and later than the previous release's)")
    sp.add_argument("--created", help="ISO timestamp (default: now, in UTC); embargoes are read on its day or today (the "
                    "earlier of the local and the UTC date), whichever is earlier")
    sp.add_argument("--text", action="append", help="<publication source_id>=<file>:<licence> to ship a redistributable text (the licence is required)")
    sp.add_argument("--keep-less-open", action="store_true", help="kg-bundle: export records less open than the bundle's "
                    "access (the graph's stewardship; public with --public; the viewer's, one project or institutions, with "
                    "--as), marked with scale_access and their project or institutions, instead of withholding them")
    sp.add_argument("--previous", metavar="DIR", help="kg-bundle: the previous release's bundle folder: its ids are kept, it is "
                    "recorded as the predecessor (bundle.json previous and changes) and its changelog is carried forward")
    sp.add_argument("--ids-from", metavar="DIR", help="kg-bundle: an earlier build whose ids to keep, without recording it as "
                    "the previous release")
    sp.add_argument("--replaced", metavar="FILE", help="kg-bundle: JSON or YAML map of a retired scale-catal id to the id of the "
                    "record it was merged into; the survivor lists the retired record's released id in replaced_ids")
    sp.add_argument("--corpus", metavar="MANIFEST", help="kg-bundle: the frozen corpus manifest; checked as scale corpus check "
                    "does, it fills bundle.json's corpus block")
    sp.add_argument("--title", help="kg-bundle: the bundle's title, which a host shows as the graph's name (default: the "
                    "graph's title when it has at most 40 characters, else its leading words)")
    sp.add_argument("--with-document", action="store_true", help="kg-bundle: kept for scripts; every kg-bundle ships its "
                    "scale-catal document (scale/graph.json, as the bundle's audience sees it, with scale/rights.yaml), "
                    "lossless, which queries and answers read; its quotes must be within their sources' caps")
    sp = add("describe", cmd_graph_describe, "labels and edge types with their properties (what a curator may use)", gr)
    sp.add_argument("names", nargs="*", help="labels or edge types (default: all)"); sp.add_argument("--domain", dest="profile", help="whose checklist to show (catalysis): its items and `when` cases next to each label")
    sp.add_argument("--spec"); out_opts(sp)
    sp = add("verify", cmd_graph_verify, "the catalysis schema manifest and its frozen versions load; every frozen directory matches its "
             "SHA256SUMS; every version's spec document keeps the digest the releases published", gr)
    out_opts(sp)
    sp = add("spec", cmd_graph_spec, "write a version's spec document (the assembled schema as canonical JSON) and print its sha256, "
             "the digest a reader binds the schema by", gr)
    sp.add_argument("--spec", help="a schema manifest (default: the catalysis manifest)")
    sp.add_argument("--domain", help="whose schema to write (catalysis)")
    sp.add_argument("--version", help="the version (default: the head); a frozen one is read from graph/frozen/")
    sp.add_argument("--all", action="store_true", help="every version of the catalysis schema (or of --domain): --out is then a "
                                                      "directory, with <domain>/scale-catal-<version>.json and SHA256SUMS")
    sp.add_argument("--out", help="the file to write (a directory with --all); without it only the digest is printed")
    sp.add_argument("--expect", metavar="SHA256", help="check that the version is the schema of this spec digest here "
                    "(exit 1 when it is not, or when the version is not held here)")
    sp = add("recipe", cmd_graph_recipe, "each preparation read as a recipe: its stages and steps in order with their "
             "conditions and inputs, and a summary read from the steps (highest temperature, time, inputs by function, "
             "gases, pH), values as reported", gr)
    sp.add_argument("graph"); sp.add_argument("--preparation", help="only this Preparation (its id)")
    sp.add_argument("--spec", help="a schema manifest (default: chosen by the document)"); out_opts(sp, ("markdown", "json"))
    sp = add("index", cmd_graph_index, "build the evidence index: a vector and term statistics per evidence quote", gr)
    sp.add_argument("file"); sp.add_argument("--index", help="index path stem (default: <graph>.evidence)")
    sp.add_argument("--embedder", default="scale-hash-v2"); out_opts(sp)
    def federation_opts(sp, identity=True):
        sp.add_argument("--graph", action="append", metavar="ALIAS=FILE",
                        help="query several graphs without merging them, each with an alias (repeatable); the "
                             "positional argument is then only the plan or query (docs/querying.md, Querying across graphs)")
        sp.add_argument("--spec-sha256", action="append", metavar="ALIAS=SHA256",
                        help="bind a graph's schema to a spec digest; another digest is spec_mismatch (repeatable)")
        if identity:
            sp.add_argument("--identity-map", help="an evidenced identity map of shared reference records across the graphs")
    sp = add("search", cmd_graph_search, "search evidence by words and meaning; hits lead to the records that cite them", gr)
    sp.add_argument("file", help="the graph (or, with --graph, the query)"); sp.add_argument("query", nargs="?")
    sp.add_argument("--index"); sp.add_argument("-k", type=_positive, default=10)
    sp.add_argument("--mode", choices=["hybrid", "vector", "keyword", "rrf"], default="hybrid")
    sp.add_argument("--published-before", help="only evidence from sources published before this date (YYYY or YYYY-MM-DD)")
    sp.add_argument("--spec", help="a schema manifest (default: chosen by each document)")
    federation_opts(sp, identity=False); out_opts(sp, ("json", "markdown"))
    sp = add("query", cmd_graph_query, "run a graph query plan (patterns, filters, evidence search, dated paths); with "
             "--graph, over several graphs without merging them", gr)
    sp.add_argument("file", help="the graph (or, with --graph, the plan)"); sp.add_argument("plan", nargs="?")
    sp.add_argument("--index"); sp.add_argument("--spec")
    federation_opts(sp); out_opts(sp, ("summary", "json", "markdown", "model"))
    sp.set_defaults(format=None)    # one graph: the summary first; several (--graph): the full result
    sp.add_argument("--offset", type=int, help="with --format model: the first row (or group) of the page")
    sp.add_argument("--page-size", type=int, help="with --format model: rows (or groups) per page")
    sp = add("compute", cmd_graph_compute, "run one graph computation (GRAPH, graph-runtime-sci) on a graph's links: "
             "paths, reachability, patterns, components, dominators, flows, rankings; witnesses mapped back to the "
             "records with their evidence", gr)
    sp.add_argument("file", help="the graph (a document, or a folder of parts)")
    sp.add_argument("--op", required=True, help="a GRAPH operation, e.g. shortest_path, reachability, components")
    sp.add_argument("--params", help="the operation's parameters as a JSON object, or @FILE (GRAPH's names: sources, "
                    "targets, scope, costs, limits, ...)")
    sp.add_argument("--spec", help="a schema manifest (default: chosen by the document)")
    sp.add_argument("--graph", action="append", metavar="ALIAS=FILE", help=argparse.SUPPRESS)   # refused: one graph
    viewer_opts(sp); out_opts(sp, ("json", "summary"))
    sp = add("plot-data", cmd_graph_plot_data, "the data of a chart (docs/analyze.md): typed points as reported, by "
             "panel (never two units or contexts on one axis), with their records, evidence and what was left out; "
             "--suggest proposes charts", gr)
    sp.add_argument("file", nargs="?", help="the graph (or, with --graph, the plot spec)")
    sp.add_argument("spec_file", nargs="?", metavar="spec", help="the plot spec (YAML or JSON)")
    sp.add_argument("--suggest", action="store_true", help="suggest charts (ready plot specs) from what the graph holds")
    sp.add_argument("--csv", help="also write the points as CSV with provenance columns")
    sp.add_argument("--spec", help="a schema manifest (default: chosen by each document)")
    federation_opts(sp); out_opts(sp)

    gap = sub.add_parser("gap", help="gap reports and GitHub issues").add_subparsers(dest="sub", required=True)
    sp = add("list", cmd_gap_list, "list gap reports in a directory", gap)
    sp.add_argument("directory"); out_opts(sp)
    sp = add("issue", cmd_gap_issue, "render (or --submit) a GitHub issue for a gap", gap)
    sp.add_argument("gap"); sp.add_argument("--submit", action="store_true"); sp.add_argument("--github-repo"); sp.add_argument("--out"); sp.add_argument("--format", default="json")
    sp = add("from-query", cmd_gap_from_query, "turn the absences of a `scale graph query` result into gap reports", gap)
    sp.add_argument("result"); sp.add_argument("--out-dir", required=True)

    ev = sub.add_parser("evidence", help="quoted evidence and publication rights: the copyright cap, withheld quotes, public access").add_subparsers(dest="sub", required=True)
    RIGHTS_HELP = "the rights file (default: the nearest rights.yaml in the document's folder or above)"
    sp = add("cap", cmd_evidence_cap, "keep each capped source's quoted text within the cap (300 characters a quote; 4,000 "
             "distinct characters and 10%% of the text a source), withholding the rest as sha256 + length in the note", ev)
    sp.add_argument("file"); sp.add_argument("--rights", help=RIGHTS_HELP)
    sp.add_argument("--texts", help="a directory of source texts (<last segment of the source id>.txt), for text_chars")
    sp.add_argument("-o", "--output", help="write the capped document here (default: report only)")
    sp = add("rehydrate", cmd_evidence_rehydrate, "restore withheld quotes from your own copy of the source texts", ev)
    sp.add_argument("file"); sp.add_argument("--texts", help="a directory of source texts (<last segment of the source id>.txt)")
    sp.add_argument("--source-text", action="append", help="<source-id>=<file>")
    sp.add_argument("-o", "--output", help="write the restored document here (default: report only)")
    sp = add("report", cmd_evidence_report, "quoted characters per source against the cap (--all: every committed document that is not a synthetic example)", ev)
    sp.add_argument("file", nargs="?"); sp.add_argument("--rights", help=RIGHTS_HELP)
    sp.add_argument("--all", action="store_true", help="every committed document that is not a synthetic example (research_data, mixed), each with its rights file")
    sp = add("gap-report", cmd_evidence_gap_report, "check a gap report (JSON: corpus, sample, themes with instances: source, "
             "locator, quote) before it leaves a data repository: every source in the rights file, every quote at most 300 "
             "characters, each source within its cap; write it as Markdown only when it passes", ev)
    sp.add_argument("file"); sp.add_argument("--rights", help="the rights file of the corpus's sources")
    sp.add_argument("--corpus", help="the corpus path: its nearest rights.yaml (in it or above, within the working directory)")
    sp.add_argument("-o", "--output", help="write the Markdown here when the report passes")
    sp = add("access", cmd_evidence_access, "every committed scale-catal document (or the given ones) states access public: graph and records (a missing access is not public)", ev)
    sp.add_argument("files", nargs="*")

    cu = sub.add_parser("source", help="one publication (a DOI or a PDF) into a scale-catal document: start a working "
                        "folder, check the graph an agent fills, finish what can be shared").add_subparsers(dest="sub", required=True)
    sp = add("start", cmd_source_start, "resolve a DOI (Crossref; an open-access PDF via Unpaywall with --email), read the "
             "PDF's page texts, and write the folder: the graph to fill (pinned schema, Source record), rights, BRIEF.md", cu)
    sp.add_argument("--doi", help="the source's DOI (a DOI, doi: CURIE or doi.org link)")
    sp.add_argument("--pdf", help="the source's PDF (when there is no open-access copy, or no DOI)")
    sp.add_argument("--text", help="the source's text instead of a PDF (pages headed [page N], or separated by form feeds)")
    sp.add_argument("--out", dest="folder", help="the working folder (default: <working directory>/<the source's slug>; the "
                    "working directory is $SCALE_WORKSPACE, by default ~/.scale/workspace; inside a data repository, its "
                    "work/sources/<slug>, with the stewardship its policy gives new documents)")
    sp.add_argument("--domain", default="catalysis", help="the checklist the graph follows (default catalysis; '' for none)")
    sp.add_argument("--version", help="the schema version to pin (default: the head)")
    sp.add_argument("--email", help="a contact address for Unpaywall (or SCALE_CONTACT_EMAIL); without one no "
                    "open-access copy is looked for")
    sp.add_argument("--contributor", help="who curates (a stewardship registry id; default: the data repository's "
                    "defaults.stewardship when --out is inside one, else scale:org/scale-researchers)")
    sp.add_argument("--project", help="the project the graph belongs to (default: ex:pub/project/<slug>, a study of this source)")
    sp = add("map", cmd_source_map, "the document map: every figure and table of the folder's PDFs (the article and each "
             "supporting-information PDF the page texts hold, found by its sha256) with its page, caption, region and "
             "kind (vector, raster, mixed, unmapped), each table's cells as TSV; writes work/doc_map.json and "
             "work/doc_map.md (needs pymupdf)", cu)
    sp.add_argument("folder")
    sp.add_argument("--si", action="append", metavar="FILE", help="a supporting-information file to look in when it is "
                    "neither at the path work/si.json records nor in pdfs/ (repeatable; matched by sha256)")
    sp = add("check", cmd_source_check, "validate the folder's graph, every quote against the page texts; conformance, "
             "gaps and the copyright cap (exit 1 on any error)", cu)
    sp.add_argument("folder")
    sp.add_argument("--derive-links", action="store_true", help="first write the REPORTED_IN links the evidence implies")
    sp = add("digest", cmd_source_digest, "one paper's graph at a glance: tests with conditions and results, whether "
             "SCALE's graphs report the same catalysts and reactions, negative results, claims, what to check first", cu)
    sp.add_argument("path", help="a curation folder (checked as source check does) or a graph file")
    sp.add_argument("--against", action="append", help="a graph to look the paper's catalysts and reactions up in "
                    "(repeatable; default: the graphs in graphs/ of a checkout)")
    out_opts(sp, ("markdown", "json"))
    sp = add("finish", cmd_source_finish, "build the evidence index; --public: a copy with quoted text capped; --bundle: a "
             "kg-bundle under bundle/", cu)
    sp.add_argument("folder"); sp.add_argument("--public", action="store_true")
    sp.add_argument("--bundle", action="store_true"); sp.add_argument("--title", help="the bundle's title (at most 40 characters)")
    cp = sub.add_parser("corpus", help="a frozen corpus manifest").add_subparsers(dest="sub", required=True)
    sp = add("check", cmd_corpus_check, "every candidate source has a status (included, or the reason it was left out) and the "
             "counts add up; prints the bundle corpus block", cp)
    sp.add_argument("manifest", help="the corpus manifest (JSON or YAML: sources with slug and status, optional counts)")
    sp.add_argument("--included", action="append", metavar="STATUS",
                    help="a status that means included (repeatable; default: in_scope, included)")
    sp.add_argument("--frozen-at", help="the date the corpus was frozen (default: the manifest's frozen_at)")
    sp.add_argument("--description", help="the corpus block's description (default: the manifest's corpus and cutoff rule)")
    sp.add_argument("--out", help="write the result here")

    pg = sub.add_parser("pages", help="readings of scanned pages by two readers: page images, positioned OCR words, "
                        "the agreement of each reading with OCR and independent second readings").add_subparsers(dest="sub", required=True)
    PAGES_HELP = "the pages folder (local: page images and OCR words reproduce the source and are never committed)"
    sp = add("render", cmd_pages_render, "page images (PNG) and the positioned words of the text layer and of OCR, per page, "
             "into DIR/<source key>/ (needs pymupdf; OCR needs tesseract, without which the pages are rendered with a "
             "warning and the text layer's words alone)", pg)
    sp.add_argument("pdf"); sp.add_argument("--source", required=True, help="the Source id the PDF is")
    sp.add_argument("--pages", required=True, help=PAGES_HELP)
    sp.add_argument("--dpi", type=int, default=200, help="the page images' resolution (the OCR reads 300 dpi)")
    sp.add_argument("--only", help="comma-separated PDF pages (default: all)")
    sp.add_argument("--no-ocr", action="store_true", help="render without OCR (the text layer's words alone; a "
                    "later render with OCR adds its words)"); out_opts(sp)
    sp = add("region", cmd_pages_region, "a 400 dpi crop of a region and what OCR reads there; with --transcription, the "
             "agreement the tool would record", pg)
    sp.add_argument("--pages", required=True, help=PAGES_HELP); sp.add_argument("--source", required=True)
    sp.add_argument("page", type=int)
    for k in ("x0", "y0", "x1", "y1"):
        sp.add_argument(k, type=float, help="page fraction, origin top left")
    sp.add_argument("--dpi", type=int, default=400)
    sp.add_argument("--transcription", help="what you read there, to see whether OCR reads the same numbers"); out_opts(sp)
    sp = add("agree", cmd_pages_agree, "write the tool's agreement onto every evidence item read from a page image, and the "
             "OCR engines used in the document's ocr_engines (never written by hand)", pg)
    sp.add_argument("doc", help="a curated document (scale-catal or a curation fragment)")
    sp.add_argument("--pages", required=True, help=PAGES_HELP); out_opts(sp)
    sp = add("check", cmd_pages_check, "the two-reader rule: each agreement recomputed (a difference from another OCR engine "
             "is a warning), a reading OCR does not confirm has a matching independent second reading, every value of a "
             "record read from an image is in a transcription or quote; exits 1 on an error", pg)
    sp.add_argument("doc"); sp.add_argument("--pages", required=True, help=PAGES_HELP)
    sp.add_argument("--second", help="second readings not yet merged ({record id#i or region id: reading})"); out_opts(sp)
    sp = add("pending", cmd_pages_pending, "the regions a second reader must read: locators and crops with a margin, never "
             "the first transcription", pg)
    sp.add_argument("doc"); sp.add_argument("--pages", required=True, help=PAGES_HELP)
    sp.add_argument("--no-crops", action="store_true", help="list the regions without rendering crops"); out_opts(sp)
    sp = add("merge-second", cmd_pages_merge_second, "copy second readings ({record id#i or region id: reading}) onto the "
             "evidence read from page images", pg)
    sp.add_argument("doc"); sp.add_argument("second"); out_opts(sp)
    sp = add("vector", cmd_pages_vector, "the values of a figure panel drawn as vector paths, read from the PDF's paths: "
             "the axes calibrated on their tick labels and marks (linear or log; at least two per axis), and by series "
             "(colour, marker shape, line style; legend label when matched) the markers, bar ends, error-bar ends and "
             "curves in data units, each with a standard uncertainty from the calibration. A raster panel (an embedded "
             "image) is refused: read it by eye (needs pymupdf)", pg)
    sp.add_argument("pdf"); sp.add_argument("page", type=int, help="the PDF page (1-based)")
    sp.add_argument("--region", required=True, help="x0,y0,x1,y1: the panel with its axes and tick labels, page "
                    "fractions, origin top left")
    sp.add_argument("--sample-x", help="comma-separated x values (data units) at which to read every crossing of each "
                    "curve; write --sample-x=-0.5,0.2 when the first is negative")
    sp.add_argument("--x-scale", choices=("auto", "linear", "log"), default="auto")
    sp.add_argument("--y-scale", choices=("auto", "linear", "log"), default="auto")
    sp.add_argument("--max-points", type=int, default=200, help="the most vertices listed per curve (default 200)")
    out_opts(sp)
    sp = add("import", cmd_pages_import, "copy page and region words from another pages folder (an older cache, another "
             "machine's) into DIR; existing files are kept unless --overwrite", pg)
    sp.add_argument("cache"); sp.add_argument("--pages", required=True, help=PAGES_HELP)
    sp.add_argument("--overwrite", action="store_true", help="replace the words already in DIR with the cache's")
    sp.add_argument("--written-here", action="store_true",
                    help="the cache was written on this machine: record this machine's OCR engine with every file"); out_opts(sp)

    rel = sub.add_parser("release", help="releases").add_subparsers(dest="sub", required=True)
    sp = add("list", cmd_release_list, "list the releases", rel)
    out_opts(sp)
    sp = add("build", cmd_release_build, "build an immutable release from the repository head (a human action)", rel)
    sp.add_argument("version")
    sp.add_argument("--out-root"); sp.add_argument("--date")
    sp.add_argument("--override-version", action="store_true",
                    help="build under a version other than scale-release.yaml's `release` (renumbering on purpose)")
    sp = add("verify", cmd_release_verify, "verify the digests of every release, or of one", rel)
    sp.add_argument("target", nargs="?"); out_opts(sp)

    chl = sub.add_parser("changelog", help="the unreleased changelog entries (fragments under changelog.d/)"
                         ).add_subparsers(dest="sub", required=True)
    add("show", cmd_changelog_show, "print the unreleased entries: the fragments, newest first, then ## Unreleased", chl)
    sp = add("collect", cmd_changelog_collect,
             "move the fragments under ## Unreleased in CHANGELOG.md and delete them (preparing a release)", chl)
    sp.add_argument("--dry-run", action="store_true", help="say what would move, change nothing")
    out_opts(sp)

    rv = sub.add_parser("review", help="human checks of curated records").add_subparsers(dest="sub", required=True)
    sp = add("sample", cmd_review_sample, "draw a reproducible sample of records for a Tier 1 human check", rv)
    sp.add_argument("graph"); sp.add_argument("--fraction", type=float); sp.add_argument("--seed", type=int, default=0)
    sp.add_argument("--full", action="store_true", help="check every record (first batches of a new pipeline)")
    sp.add_argument("--include-flagged", action="store_true", help="add records with warnings or checklist violations")
    sp.add_argument("--spec", help="a schema manifest (default: chosen by the document)"); out_opts(sp)

    sp = add("values", cmd_review_values, "check every numeric value against its as_reported text and its record's "
                                           "quotes, and write a review sheet: flagged values first", rv)
    sp.add_argument("graph"); sp.add_argument("--all", action="store_true", help="list every value, not only the "
                                                                                 "flagged and unverifiable ones")
    sp.add_argument("--strict", action="store_true", help="exit 1 when a value is flagged (with --checks/--key: or a "
                                                          "key value is not scientifically reviewed)")
    sp.add_argument("--checks", help="a reviewer's checks (JSON or YAML): scientific review of the key values, reported "
                                     "apart from machine validation")
    sp.add_argument("--key", action="append", help="property path pattern of the key values (e.g. 'results.*'; "
                                                   "repeatable; default: every value)")
    sp.add_argument("--template", help="write a blank checks file with one entry per key value here")
    out_opts(sp, ("markdown", "json"))

    sp = add("trace-ai", cmd_trace_ai, "the TRACE-AI checklist read on a document's records: what they support, the gaps, "
                                       "and what a person checks in the source (docs/trace-ai.md)")
    sp.add_argument("graph"); sp.add_argument("--source", help="only the records of this Source (its id)")
    sp.add_argument("--spec", help="a schema manifest (default: chosen by the document)"); out_opts(sp, ("markdown", "json"))

    sc = sub.add_parser("schema", help="a schema change on a branch: its diff, the version bump, its checks").add_subparsers(
        dest="sub", required=True)
    for name, fn, hlp in (("diff", cmd_schema_diff, "what the branch changes in the schema against the base, its kind "
                           "(breaking or additive) and the version that follows"),
                          ("check", cmd_schema_check, "what a schema change must carry: the version raised by the rule, the "
                           "base frozen, the migration step (and rule, if breaking), tests, a CHANGELOG line (exit 1 if not)"),
                          ("bump", cmd_schema_bump, "freeze the base version, raise the version (breaking: the second number; "
                           "otherwise the third) in every file that states it, and register the migration step")):
        sp = add(name, fn, hlp, sc)
        sp.add_argument("--base", default="origin/main", help="git ref the change merges into (default: origin/main)")
        if name == "bump":
            sp.add_argument("--note", help="the migration step's note (default: the kind of change)"); out_opts(sp)
        else:
            sp.add_argument("--json", action="store_true", help="machine-readable result")
        if name == "check":
            sp.add_argument("--comment", help="also write the reviewer's summary (Markdown) here")

    sp = add("mappings", cmd_schema_mappings, "SCALE's terms mapped to ontology terms (core/mappings/, domain/mappings/): "
             "list them, check them, export a layer's set as SSSOM, or show the subdomains of catalysis research", sc)
    sp.add_argument("--layer", choices=["all", "kernel", "catalysis"], default="all", help="whose set (default: both)")
    sp.add_argument("--subdomains", action="store_true", help="the subdomains of catalysis research (Ontologies4Cat): "
                    "what SCALE records for each and how the ontologies are rated for it")
    sp.add_argument("--check", action="store_true", help="check the registry and the sets against the head schema "
                    "(exit 1 on an error; scale domains check runs it too)")
    sp.add_argument("--json", action="store_true", help="--check: machine-readable result")
    sp.add_argument("--out", help="write output to a file")
    sp.add_argument("--format", choices=["text", "json", "sssom"], default="text",
                    help="text (default), json, or sssom (SSSOM TSV, one layer)")

    sp = add("check", cmd_check, "run every check of CI's test jobs (tests, release digests, schemas, domains, "
             "competency questions, style, links, invalid fixtures)")
    sp.add_argument("--fast", action="store_true", help="skip the unit tests")

    sp = add("call", cmd_call, "call an agent tool: scale call <tool> '<json>' (no tool: list tools)")
    sp.add_argument("tool", nargs="?", help="tool name, with or without the scale_ prefix (e.g. status, query)")
    sp.add_argument("arguments", nargs="?", help="JSON object of arguments, or - to read from stdin")
    sp.add_argument("--workspace", help=WS_HELP)
    sp.add_argument("--compact", action="store_true", help="single-line JSON output")

    sp = add("ask", cmd_ask, "answer a question about a graph in a fixed loop of a few model calls: the model writes one "
             "plan, SCALE's executor runs it (revised with explain's diagnostics when it fails or finds nothing), and "
             "the model writes the answer from the rows, checked by code (docs/answering.md)")
    sp.add_argument("graph", help="a scale-catal document, or a folder of a graph kept as parts")
    sp.add_argument("question")
    sp.add_argument("--model", default=None, help="the model id (default: claude-opus-5-5; the key from the environment)")
    sp.add_argument("--depth", choices=["fast", "thorough", "deep"], default="fast",
                    help="fast (default: 8 passages, 3 worked plans, 2 revisions) or thorough (16, 5, 4, and a second "
                         "retrieval route before an absence); deep is the query-graph skill's tool loop, not this command")
    sp.add_argument("--max-revisions", type=int, default=None,
                    help="plan revisions after an error or an empty result (default: the depth's)")
    sp.add_argument("--format", choices=["markdown", "json"], default="markdown"); sp.add_argument("--out")

    sp = add("serve", cmd_serve, "serve the agent tools over local HTTP with an OpenAPI description")
    sp.add_argument("--host", default="127.0.0.1"); sp.add_argument("--port", type=int, default=8765)
    sp.add_argument("--workspace", help=WS_HELP)
    sp.add_argument("--graph", action="append", metavar="FILE",
                    help="serve this scale-catal document, or the one a kg-bundle zip ships, to the graph explorer "
                         "(Local SCALE: its tool calls run here, over the whole document); repeatable")
    sp.add_argument("--allow-origin", action="append", metavar="ORIGIN",
                    help="a web page allowed to call this server besides the published explorer and pages on this "
                         "machine's loopback (e.g. https://example.org); repeatable")
    once = sp.add_mutually_exclusive_group()
    once.add_argument("--install", action="store_true",
                      help="start this server with the computer (a login item of this user) and now: the graph "
                           "explorer's Local SCALE then connects by itself and gives it the graph it opens")
    once.add_argument("--uninstall", action="store_true", help="remove what --install registered and stop the server")

    sp = add("mcp", cmd_mcp, "serve the agent tools and skills over MCP (stdio)")
    sp.add_argument("--workspace", help=WS_HELP)

    sp = add("tools", cmd_tools, "print agent tool definitions (JSON Schema, OpenAPI or MCP form)")
    sp.add_argument("--format", choices=["jsonschema", "openapi", "mcp"], default="jsonschema"); sp.add_argument("--out")

    sk = sub.add_parser("skills", help="agent skills").add_subparsers(dest="sub", required=True)
    sp = add("install", cmd_skills_install, "copy the versioned skills (each SKILL.md with its folder, e.g. references/) into "
             "an agent's skills directory", sk)
    sp.add_argument("target", help="your agent's skills folder")
    sp.add_argument("--release"); sp.add_argument("--force", action="store_true")

    tr = sub.add_parser("triage", help="community feedback → a weekly digest for the reviewers").add_subparsers(dest="sub", required=True)
    sp = add("ingest", cmd_triage_ingest, "fetch and classify feedback into queue.json", tr)
    sp.add_argument("--out", required=True); sp.add_argument("--github-repo")
    sp.add_argument("--since", default="auto", help="ISO time, 'auto' (since last digest) or omit history with a date")
    sp.add_argument("--from-file", help="raw GitHub objects as JSON (offline or exported)")
    sp = add("propose", cmd_triage_propose, "attach proposals (rules and/or an external agent system) and render digest.md", tr)
    sp.add_argument("dir"); sp.add_argument("--proposals", help="proposals.json from any agent system (validated)")
    sp.add_argument("--strict", action="store_true", help="exit 1 if any external proposal is rejected")
    sp.add_argument("--agent-command", help="any program called as: <command> <queue.json> <proposals.json>")
    sp = add("publish", cmd_triage_publish, "open the digest issue and notify threads (dry run unless --publish)", tr)
    sp.add_argument("dir"); sp.add_argument("--github-repo"); sp.add_argument("--publish", action="store_true")

    sp = add("catalogue", cmd_catalogue, "render a readable catalogue of a scale-catal document with a comment link per record")
    sp.add_argument("graph"); sp.add_argument("--out", required=True); sp.add_argument("--github-repo")

    sp = add("thread", cmd_thread, "an issue or pull request with every comment, review and line comment (read-only)")
    sp.add_argument("number", type=int); sp.add_argument("--github-repo"); out_opts(sp, ("markdown", "json"))

    sp = add("suggest", cmd_suggest, "print a pre-filled link for commenting on a record or topic")
    sp.add_argument("--record"); sp.add_argument("--text"); sp.add_argument("--title"); sp.add_argument("--github-repo")

    sp = add("fmt", cmd_fmt, "rewrite JSON documents in canonical form (--check to only report)")
    sp.add_argument("paths", nargs="*"); sp.add_argument("--check", action="store_true")

    sp = add("lint", cmd_lint, "check YAML style, naming rules and canonical JSON (see docs/style.md)")

    sp = add("links", cmd_links, "check that every relative link in the live Markdown documentation resolves")

    # `scale domain …` is the same group (the folder is domain/)
    dm = sub.add_parser("domains", aliases=["domain"], help="the two layers: the science kernel (core/CORE.yaml) and the catalysis "
                        "domain (domain/DOMAIN.yaml, with its schema manifest); also `scale domain`").add_subparsers(
        dest="sub", required=True)
    sp = add("list", cmd_domains_list, "list the declared domain in domain/ (catalysis) with status, the schema version and its maintainers", dm)
    sp.add_argument("--format", choices=["text", "json"], default="text"); sp.add_argument("--out")
    sp = add("check", cmd_domains_check, "check core/CORE.yaml and domain/DOMAIN.yaml: complete, compatible, no redeclared "
             "identifiers, routed in CODEOWNERS, example documents valid (repository checkout root only)", dm)
    sp.add_argument("names", nargs="*", help="the domain's name (catalysis); the core's checks always run")
    sp.add_argument("--json", action="store_true", help="machine-readable result")
    sp.add_argument("--no-examples", action="store_true", help="skip validating the example documents")
    sp = add("cq", cmd_domains_cq, "run the competency questions (domain/competency/*.yaml: a graph query plan "
             "over public examples and its expected answer)", dm)
    sp.add_argument("names", nargs="*", help="the domain's name (catalysis; default: it)")
    sp.add_argument("--json", action="store_true", help="machine-readable result")

    ci = sub.add_parser("ci", help="checks CI runs on pull requests").add_subparsers(dest="sub", required=True)
    sp = add("spec-changes", cmd_ci_spec_changes, "fail when a branch modifies archived releases or frozen versions, "
             "or changes the schema without what it must carry (scale schema check); print who must review", ci)
    sp.add_argument("--base", required=True, help="git ref the pull request targets (e.g. origin/main)")
    sp.add_argument("--head", default="HEAD", help="git ref of the branch (default: HEAD)")
    sp.add_argument("--json", action="store_true", help="machine-readable result")


    kg = sub.add_parser("kg", help="a knowledge-graph data repository (a folder of curated documents kept apart from this repository)").add_subparsers(dest="sub", required=True)
    sp = add("update", cmd_kg_update, "move every catalysis scale-catal document under a directory to the head (or "
             "--to) schema version through the registered steps, validate, and write in place (not with --dry-run)", kg)
    sp.add_argument("--data", default=".", help="the data directory (default: the current directory)")
    sp.add_argument("--domain", default="catalysis", help="whose schema the documents follow (default: catalysis)")
    sp.add_argument("--to", help="the target schema version (default: the head version of the catalysis schema)")
    sp.add_argument("--dry-run", action="store_true", help="report only; write nothing")
    sp.add_argument("--no-index", action="store_true", help="do not rebuild the evidence index of a changed document")
    sp.add_argument("--out", help="also write the report (JSON) here")

    gd = sub.add_parser("guard", help="git hooks that keep private data out of a repository whose readers may not read "
                        "it (docs/private-data.md)").add_subparsers(dest="sub", required=True)
    sp = add("install", cmd_guard_install, "write the pre-commit and pre-push hooks into a clone (this repository, or a "
             "data repository); they prevent accidents only (--no-verify skips them)", gd)
    sp.add_argument("--path", help="the clone (default: the git repository of the current directory)")
    sp.add_argument("--force", action="store_true", help="keep an existing hook of another origin and run it after the guard")
    sp = add("check", cmd_guard_check, "check the staged snapshot (--staged), every tracked file (--all), or every "
             "commit a push sends (--push REMOTE [RANGE]; without a range, git's pre-push lines on stdin): documents "
             "every reader of the repository may read, well formed, quotes within the copyright cap, no undeclared raw "
             "data; exit 1 when anything is refused", gd)
    sp.add_argument("--staged", action="store_true", help="the snapshot the next commit records (the index)")
    sp.add_argument("--all", action="store_true", help="every path of the index (or of --rev)")
    sp.add_argument("--rev", help="with --all: a commit to check instead of the index")
    sp.add_argument("--push", nargs="+", metavar="REMOTE [RANGE]", help="the remote pushed to and, optionally, a range")
    sp.add_argument("--url", help="with --push: the remote's URL (default: git remote get-url)")
    sp.add_argument("--path", help="the clone (default: the git repository of the current directory)")
    sp.add_argument("--json", action="store_true", help="machine-readable result")

    da = sub.add_parser("data", help="data of one's own: a private data repository (docs/private-data.md), the "
                        "design matrix for experiment-design agents, and tabular data (a CSV file or an .xlsx sheet) into "
                        "a document by a built-in or declarative mapping, with checks of the cells it cites"
                        ).add_subparsers(dest="sub", required=True)
    sp = add("init", cmd_data_init, "scaffold a data repository: a policy (readers, remotes, raw data, egress; "
             "scale-data.yaml), rights.yaml, a README, ignored raw/index/exports/cache/work folders, a starter document "
             "graphs/lab.json, the guard's hooks, mode 0700 and no remote", da)
    sp.add_argument("directory", help="a new or empty folder outside any git repository")
    sp.add_argument("--access", default="project", choices=["public", "consortium", "project", "institution"],
                    help="who reads the repository (default: project)")
    sp.add_argument("--project", help="the project id (required for --access project)")
    sp.add_argument("--institution", action="append", help="an institution id (for --access institution; repeat)")
    sp.add_argument("--contributor", help="who contributes the starter document's data (default: the first "
                    "--institution, else <prefix>:org/my-lab)")
    sp.add_argument("--title", help="the README's title")
    sp = add("new", cmd_data_new, "write an empty, valid research_data document: the header pinning the schema "
             "version, its stewardship (the arguments, else the defaults of the data repository holding it) and the "
             "Project and Institution records it names", da)
    sp.add_argument("doc", help="the new document (a .json file)")
    sp.add_argument("--project", help="the project id (default: the data repository's defaults.stewardship)")
    sp.add_argument("--contributor", help="the contributing institution's id (default: the data repository's)")
    sp.add_argument("--access", choices=["public", "consortium", "project", "institution"],
                    help="who may read it (default: the data repository's, else project)")
    sp.add_argument("--title", help="the graph's title (default: the file's name)")
    sp = add("matrix", cmd_data_matrix, "a typed table (CSV) and its canonical JSON manifest from a query plan over one "
             "or several graphs and a matrix contract: explicit row identity, feature and outcome roles, typed "
             "missingness, provenance and the answer's access; ambiguous pivots and incompatible outcomes refused", da)
    sp.add_argument("--plan", required=True, help="the graph query plan (YAML or JSON)")
    sp.add_argument("--contract", required=True, help="the matrix contract (YAML or JSON)")
    sp.add_argument("--out", required=True, help="the directory to write matrix.csv and matrix.manifest.json into")
    sp.add_argument("--spec", help="a schema manifest (default: chosen by each document)")
    federation_opts(sp)
    sp = add("plot-table", cmd_data_plot_table, "the data of a chart of a linked data file (CSV): its columns' units read "
             "from the headers, each cell a number, a bound or text, the file's sha256 checked against the graph's "
             "record and the rows the graph cites marked (docs/analyze.md)", da)
    sp.add_argument("table", help="the data file (CSV)")
    sp.add_argument("spec_file", metavar="spec", help="the table plot spec (YAML or JSON): x, y, series, facet name columns")
    sp.add_argument("--graph-file", help="the graph that records the file (with --dataset)")
    sp.add_argument("--dataset", help="the Dataset (or TimeSeries) record of the file: its sha256 and the rows cited")
    sp.add_argument("--sha256", help="the digest the file should have (default: the Dataset's)")
    sp.add_argument("--csv", help="also write the points as CSV")
    out_opts(sp)
    sp = add("add", cmd_data_add, "compile a data file into records of a document by a mapping (mapping_version 1 or 2; "
             "scale data match writes one): a Dataset with its sha256 and table, records with stable ids, each value "
             "citing its cell; refuses duplicate keys, conflicts, unresolved references, malformed numbers and what "
             "would not validate", da)
    sp.add_argument("file", help="the data file: a CSV file (scale_csv_v1), or, by a version 2 mapping's input block, a "
                    "CSV file of another dialect or a sheet of an .xlsx workbook")
    sp.add_argument("--map", required=True, help="the mapping (YAML, mapping_version 1 or 2)")
    sp.add_argument("--into", required=True, help="the destination document (an existing .json file)")
    sp.add_argument("--dry-run", action="store_true", help="print what would be written; write nothing")
    out_opts(sp, ("text", "json"))
    sp = add("match", cmd_data_match, "find the built-in mapping (domain/data-mappings) that fits a data file (CSV of "
             "any common dialect, or a sheet of an .xlsx workbook): the columns each role binds, the wide columns it "
             "melts, their units, what is uncertain (never guessed silently) and a mapping to save for scale data add", da)
    sp.add_argument("file", nargs="?", help="the data file (.csv, .tsv, .txt or .xlsx)")
    sp.add_argument("--list", action="store_true", help="list the built-in mappings and their roles")
    sp.add_argument("--sheet", help="the workbook's sheet (default: every sheet is tried)")
    sp.add_argument("--header-row", type=int, help="the header's row number, from 1 (default: found)")
    sp.add_argument("--range", help="the cells to read, as an A1 range (B3:H20)")
    sp.add_argument("--delimiter", help="a CSV file's delimiter (default: detected)")
    sp.add_argument("--encoding", help="a CSV file's encoding (default: detected)")
    sp.add_argument("--decimal", choices=[".", ","], help="the decimal mark (default: detected)")
    sp.add_argument("--template", help="match this built-in mapping only")
    sp.add_argument("--bind", action="append", metavar="ROLE=COLUMN", help="bind a role to a column (repeatable); "
                    "settles an uncertain or missing binding")
    sp.add_argument("--namespace", default="lab", help="the prefix of the ids the mapping makes (default: lab)")
    sp.add_argument("--origin", choices=["recorded", "computed", "reported", "synthetic"],
                    help="the records' origin (default: the mapping's; recorded needs a recording time)")
    sp.add_argument("--recorded-at", help="when the data were recorded (ISO 8601 with a time zone), for every record")
    sp.add_argument("--top", type=int, default=3, help="how many mappings to return, best first (default 3)")
    sp.add_argument("--save", help="write the best mapping (YAML) to this file")
    sp.add_argument("--force", action="store_true", help="replace the file --save names")
    out_opts(sp, ("text", "json"))
    sp = add("verify", cmd_data_verify, "check a document's tabular Datasets against local copies: the sha256 of the "
             "bytes and that each cited cell holds the recorded value (unverified when a file is not at hand; nothing "
             "is fetched)", da)
    sp.add_argument("doc", help="the document")
    sp.add_argument("--file", action="append", metavar="ID=PATH",
                    help="a local copy of a Dataset's file (repeatable; default: its uri when that is a local path, "
                    "relative to the document)")
    sp.add_argument("--require-all", action="store_true", help="fail unless every Dataset is verified")
    out_opts(sp, ("text", "json"))

    st = sub.add_parser("site", help="the static site: the graph explorer, published by GitHub Pages").add_subparsers(
        dest="sub", required=True)
    sp = add("build", cmd_site_build, "write the site: the pages of site/, the repository's graphs and their query plans, "
             "and the scale package the explorer runs in the browser (Pyodide)", st)
    sp.add_argument("--out", default="_site", help="the folder to write (emptied first; default _site)")
    sp = add("add-source", cmd_add_source, "turn any source into a graph: a table (CSV, .xlsx) is matched to a built-in "
             "mapping and imported when nothing is uncertain (else it asks), a publication (PDF, DOI, text) starts a "
             "curation folder that --finish folds in, a graph (.json) is validated and merged with --merge "
             "(docs/data.md); exit 1 when it asks back or refuses, nothing written")
    sp.add_argument("source", nargs="*", help="a file (PDF, CSV, .xlsx, JSON graph, text) or a DOI; up to 5 files or DOIs, each added "
                    "in turn into the one document (the options apply to each)")
    sp.add_argument("--into", required=True, help="the destination document (scale data new makes one; scale data init "
                    "makes graphs/lab.json)")
    sp.add_argument("--finish", metavar="FOLDER", help="fold a checked curation folder's graph into the document")
    sp.add_argument("--dry-run", action="store_true", help="say what would be written; write nothing")
    sp.add_argument("--kind", choices=["table", "document", "graph"], help="how to read the file (default: detected)")
    sp.add_argument("--sheet", help="a table: the workbook's sheet")
    sp.add_argument("--header-row", type=int, help="a table: the header's row number, from 1")
    sp.add_argument("--range", help="a table: the cells to read, as an A1 range (B3:H20)")
    sp.add_argument("--data-rights", choices=["own", "open", "public_domain", "restricted", "in_copyright"],
                    help="a table: the rights of its cells, which the document quotes (default own: the project's own "
                         "data; a table from a publication is asked about)")
    sp.add_argument("--recorded-at", help="a table: when the data were recorded (ISO 8601 with a time zone)")
    sp.add_argument("--origin", choices=["recorded", "computed", "reported", "synthetic"],
                    help="a table: the records' origin (reported: a table from a publication)")
    sp.add_argument("--bind", action="append", metavar="ROLE=COLUMN", help="a table: bind a role to a column (repeatable)")
    sp.add_argument("--confirm", action="append", metavar="ID", help="a table: accept an assumption it asked about "
                    "(unit:<column>; repeatable)")
    sp.add_argument("--template", help="a table: use this built-in mapping (scale data match --list)")
    sp.add_argument("--namespace", help="a table: the prefix of the ids it makes (default: the project id's prefix)")
    sp.add_argument("--from-source", metavar="SOURCE_ID", help="a table: the publication (a Source of the document) "
                    "the data belong to; the Dataset is REPORTED_IN it")
    sp.add_argument("--locator", help="with --from-source: where in the publication (Table 2, SI section S3)")
    sp.add_argument("--doi", help="a document: its DOI, when the file is its PDF or text")
    sp.add_argument("--email", help="a DOI: a contact address for the open-access lookup (or SCALE_CONTACT_EMAIL)")
    sp.add_argument("--source-kind", help="a document: article, patent, thesis, report, book, preprint, ... (default: "
                    "the DOI's, else article)")
    sp.add_argument("--merge", action="store_true", help="a graph: merge it into the document (default: validate only)")
    out_opts(sp, ("text", "json"))
    sp = add("status", cmd_status, "print the implementation-status inventory")
    sp.add_argument("--format", choices=["text", "json", "markdown"], default="text"); sp.add_argument("--out")
    return p


def _utf8_streams() -> None:
    """Write UTF-8 to stdout and stderr whatever the locale's code page is. On Windows a pipe or a file
    gets cp1252 or gbk, and "−" or "γ" in a curated value would stop a command with UnicodeEncodeError."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None and (getattr(stream, "encoding", "") or "").lower().replace("-", "") != "utf8":
            reconfigure(encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    _utf8_streams()
    args = build_parser().parse_args(argv)
    try:
        rc = args.fn(args)
        return int(rc or 0)
    except ScaleError as exc:
        print(f"scale: error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
