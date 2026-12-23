"""One source's graph into a graph kept as parts (catal-commons): is it there already, and the files that add it.

A graph of one source (``scale source start | check | finish``, or any scale-catal document with one Source record)
is contributed to a parts folder (docs/graph-parts.md) in four steps, all deterministic:

1. **Already there?** ``find`` compares its Source with every Source of the folder: the same DOI (normalized), the
   same identifier of another kind (a patent number), the same digest of the text it was read from, or the same title
   (letters and digits only, any case) and year. A match is the answer, and nothing is written.
2. **Ids.** The source's records move into the folder's namespace (``<ns>/source/<slug>``, ``<ns>/<slug>/…``), and
   every other record of its namespace too (shared records: species, reactions). The steward and project the one-source
   graph names are left out: the folder has its own; so are the project and institutions a record's own stewardship
   names (a graph merged into a reader's private graph on the way keeps them there), the record staying public. Every
   string equal to a moved id is rewritten, so references in
   properties and evidence follow.
3. **Rights.** The source's rights entry joins the folder's ``rights.yaml``, held to the commons' licence rule
   (``rights.commons_rights``: an ``open`` source under any licence but CC BY is taken as in copyright, since the
   commons' records are CC-BY-4.0), and its quotes are capped again under the folder's limits (``limits: 0`` in
   graphs/: no quoted text of a source in copyright, kept as sha256 and length).
4. **Parts, with repeats discarded.** The source becomes ``sources/<slug>.json`` (``parts/sources/<slug>.json`` in a
   folder of the older layout, ``graphparts.parts_root``). A shared record the folder
   holds already, by id or by identity (``_identity``: the same label and the same identifier, InChI, SMILES, ORCID
   or ROR, else the same name with no conflicting formula), is not added again: the contribution's references point
   to the folder's record, which gains the source's evidence items and the properties it did not state; a value
   equal to the one it holds is a repeat, and a different one is left out and reported (``conflicts``) for the
   reviewer. A link the folder holds already (the same ends, type and statement besides its evidence), or one the
   contribution states twice, is a repeat too: dropped, its evidence added to the link kept; two links of the same
   ends and type that state different things are both kept. Repeats are never merged and never counted
   (``repeats``). The parts must build and the graph must validate, with every quote within the cap, or nothing is
   returned.
5. **Credit.** With a contributor (a GitHub login), the contribution is added to the folder's ``contributors.yaml``:
   who, which source, on which day, the records, links and properties its part adds (``records``, ``links``,
   ``props``), its evidence-backed triples (``triples``: the statements it adds) and how complete it is by the domain
   checklist (``completeness``). ``leaderboard`` ranks the contributors from it by the points of the papers they
   added (``points``, ``SCORING``), which nobody else's contribution changes.

``scale graph contribute G --to graphs/catal-commons [--rights R] [--write]`` runs it; the web service opens the pull
request with the files it returns.
"""

from __future__ import annotations

import copy
import datetime as _dt
import html
import json
import math
import re
from pathlib import Path

from . import graphparts, pgraph, pgraph_profiles, rights
from .util import ScaleError, dump_canonical, dump_yaml, load_yaml


def _norm_doi(v) -> str | None:
    m = re.search(r"10\.\d{4,9}/\S+", str(v or ""))
    return m.group(0).lower().rstrip(".") if m else None


def _norm_title(v) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(v or "").lower())


def _keys(src: dict) -> dict[str, str]:
    """What identifies a Source: its DOI, other identifiers, the digest of its text, its title with its year."""
    p = src.get("props") or {}
    out = {}
    doi = _norm_doi(p.get("doi")) or _norm_doi((p.get("identifiers") or {}).get("doi"))
    if doi:
        out["doi"] = doi
    for kind, v in sorted((p.get("identifiers") or {}).items()):
        if kind != "doi" and v:
            out[f"identifier:{kind}"] = re.sub(r"[^A-Z0-9]+", "", str(v).upper())
    if p.get("text_sha256"):
        out["text_sha256"] = str(p["text_sha256"])
    if len(_norm_title(p.get("title") or p.get("name"))) >= 12:
        out["title_year"] = f"{_norm_title(p.get('title') or p.get('name'))}|{p.get('year') or ''}"
    return out


def unidentified(doc: dict) -> list[str]:
    """The Sources of a graph that catal-commons could not recognize if they came again: no DOI, no other identifier,
    no file digest, and no title with a year that is more than the id's slug (a graph curated from a file whose DOI was
    never read names the source by the file). :func:`find` matches on nothing else, so such a source contributed
    twice is added twice; the explorer's Contribute and the intake say so."""
    out = []
    for n in sources_of(doc):
        k = _keys(n)
        title = (n.get("props") or {}).get("title") or (n.get("props") or {}).get("name") or ""
        slugged = _norm_title(title) == _norm_title(n["id"].rsplit("/", 1)[-1])
        if not ({"doi", "text_sha256"} & set(k) or any(x.startswith("identifier:") for x in k)
                or (k.get("title_year", "").split("|")[-1] and not slugged)):
            out.append(n["id"])
    return out


def sources_of(doc: dict) -> list[dict]:
    return [n for n in doc.get("nodes") or [] if n.get("label") == "Source"]


def contribution_files(doc: dict) -> dict:
    """A graph of up to several sources as the intake takes it, one graph per source (``scale graph split``): each
    source's own records and links, with the shared records of its own namespace its links reach or its values name
    (species, reactions, people) and those links between shared records reach from them, each with the evidence that source gives only (another source's evidence on it comes in that source's
    file). Records of another namespace (a data file read on its own, the graph's project and lab) belong to no
    source and are left out, counted. Returns {files: [{slug, doc}], left_out: {count, labels}}."""
    from collections import Counter
    from . import graphparts
    parts = graphparts.split(doc)
    header = {k: v for k, v in doc.items() if k not in ("nodes", "links")}
    shared = {n["id"]: n for n in parts["shared"]["nodes"]}
    files, used = [], set()
    for slug, part in sorted(parts["sources"].items()):
        ns = part["source"].split("/source/", 1)[0] + "/"
        own = {n["id"] for n in part["nodes"]}
        reach = {e[k] for e in part["links"] for k in ("source", "target")} - own
        reach |= graphparts._strings([{k: v for k, v in (r.get("props") or {}).items() if k != "evidence"}
                                      for r in part["nodes"] + part["links"]])        # a value's target, a species named
        keep = {i for i in reach if i in shared and i.startswith(ns)}
        while True:                                  # and what links between shared records reach from those
            more = {e["target"] for e in parts["shared"]["links"] if e["source"] in keep
                    and e["target"] in shared and e["target"].startswith(ns)} - keep
            if not more:
                break
            keep |= more
        nodes = part["nodes"] + [shared[i] for i in sorted(keep)]
        ids = own | keep

        def mine(r: dict) -> dict:                   # a shared record keeps the evidence of this source's records only
            ev = (r.get("props") or {}).get("evidence")
            if not ev or r["id"] in own:
                return r
            props = {k: v for k, v in r["props"].items() if k != "evidence"}
            kept = [e for e in ev if isinstance(e, dict) and e.get("source") in own]
            return {**r, "props": {**props, "evidence": kept} if kept else props}
        nodes = [mine(n) for n in nodes]
        links = [mine(e) for e in part["links"] + parts["shared"]["links"] if e["source"] in ids and e["target"] in ids]
        used |= ids
        files.append({"slug": slug, "doc": {**header, "nodes": nodes, "links": links}})
    out = [n for n in doc.get("nodes") or [] if n["id"] not in used]
    return {"files": files, "left_out": {"count": len(out), "labels": dict(Counter(n["label"] for n in out))}}


# How a graph leaves a reader's browser for catal-commons (site/worker.js) when its source's licence is not one the
# commons keeps text under, as Crossref records it for the source's DOI (licence_check): every quote withheld. The
# intake reads the licence again and takes such a source as in copyright too.
BROWSER_RIGHTS = {"class": "in_copyright", "licence": "not verified", "quote_chars": 0, "source_chars": 0,
                  "basis": "contributed from a reader's browser"}


def licence_check(src: dict, lookup, today: str) -> dict:
    """Whether catal-commons keeps a source's quotes: ``{rights, why}``, ``rights`` the entry
    :func:`rights.registry_rights` gives for the Crossref record of the Source's DOI (None: in copyright), ``why`` the
    reason in words. ``lookup`` maps a DOI to Crossref's answer for it (``/works/<doi>``, as text); None, a failure, or
    an answer for another DOI reads as no answer. A Source without a DOI is in copyright."""
    doi = rights.doi_of(src)
    if not doi:
        return {"rights": None, "why": "the source names no DOI"}
    try:
        body = lookup(doi) if lookup else None
        msg = json.loads(body)["message"] if body else None
    except Exception:  # noqa: BLE001  (a network or registry failure is an answer: not verified)
        msg = None
    if isinstance(msg, dict) and _norm_doi(msg.get("DOI")) not in (None, doi):
        msg = None
    entry, why = rights.registry_rights(msg, doi, today)
    return {"rights": entry, "why": why}


def contribution(doc: dict, registry: dict[str, str] | None = None, today: str | None = None) -> dict:
    """The graph as the graph explorer's Contribute sends it (site/worker.js): :func:`contribution_files`, each file's
    quotes kept when Crossref records its source, by its DOI, under a licence catal-commons keeps text under (public
    domain or CC BY, :func:`licence_check`; ``registry`` maps each DOI to Crossref's answer, which the page asked for),
    and the Source then states that licence (``licence``), which the commons intake reads again before folding it in;
    otherwise every quote withheld (kept as sha256 and length). Returns {files: [{slug, doc, withheld, kept, licence |
    why}], left_out, unidentified}. The project and institutions a stewardship names, the header's or a record's, are
    the contributor's own and are left out: only the access is sent."""
    today = today or _dt.date.today().isoformat()
    head = doc.get("graph") or {}
    st = head.get("stewardship") if isinstance(head.get("stewardship"), dict) else {}
    theirs = {st.get("project"), *(st.get("contributed_by") or [])} - {None}
    if theirs:
        head = {**head, "stewardship": {k: v for k, v in st.items() if k not in ("project", "contributed_by")}}
    split = contribution_files({**doc, "graph": head})
    for f in split["files"]:
        f["doc"] = {**f["doc"], "nodes": [_unstewarded(n) for n in f["doc"]["nodes"] if n["id"] not in theirs],
                    "links": [_unstewarded(e) for e in f["doc"]["links"] if not {e["source"], e["target"]} & theirs]}
    files = []
    for f in split["files"]:
        src = sources_of(f["doc"])[0]
        check = licence_check(src, registry.get if registry else None, today)
        entry, d = check["rights"], f["doc"]
        if entry:
            d = {**d, "nodes": [{**n, "props": {**(n.get("props") or {}), "licence": entry["licence"]}}
                                if n["id"] == src["id"] else n for n in d["nodes"]]}
        capped, rep = rights.cap(d, {src["id"]: entry or dict(BROWSER_RIGHTS)})
        files.append({"doc": capped, "withheld": rep["withheld"], "kept": rep["kept"], "slug": f["slug"],
                      **({"licence": entry["licence"]} if entry else {"why": check["why"]})})
    return {"files": files, "left_out": split["left_out"], "unidentified": unidentified(doc)}


def find(doc: dict, parts: dict, folder: str | Path | None = None) -> list[dict]:
    """The folder's Sources that are the document's Source: ``[{source, file, by}]`` (empty: not there); ``file`` is
    the part's path relative to ``folder``, in its layout (flat when no folder is given). The same title and year
    alone is no match when both state an identifier of one kind that differs (sibling patents)."""
    mine = sources_of(doc)
    if len(mine) != 1:
        raise ScaleError(f"a contribution holds one Source record; this document has {len(mine)}")
    want = _keys(mine[0])
    hits = []
    for slug, part in sorted(parts["sources"].items()):
        for n in sources_of(part):
            have = _keys(n)
            by = sorted(k for k in want if k in have and have[k] == want[k])
            # the same title and year is not the same source when both state an identifier of one kind that differs
            # (sibling patents share a title and a year; two papers of one title do too)
            differ = any(k in have and have[k] != want[k] for k in want if k != "title_year")
            if by and not (by == ["title_year"] and differ):
                rel = f"{graphparts.SOURCES}/{slug}.json"
                hits.append({"source": n["id"], "file": graphparts.part_path(folder, rel) if folder else rel, "by": by})
    return hits


def _rename(obj, ids: dict[str, str]):
    if isinstance(obj, str):
        return ids.get(obj, obj)
    if isinstance(obj, list):
        return [_rename(x, ids) for x in obj]
    if isinstance(obj, dict):
        return {k: _rename(v, ids) for k, v in obj.items()}
    return obj


_IDENTIFYING = ("inchi", "smiles", "orcid", "ror")


def _identity(n: dict) -> list[tuple]:
    """What makes two shared records the same thing, strongest first: an external identifier, else the name."""
    p = n.get("props") or {}
    keys = [(n.get("label"), f"identifier:{k}", re.sub(r"\s+", "", str(v)).lower())
            for k, v in sorted((p.get("identifiers") or {}).items()) if v]
    keys += [(n.get("label"), k, re.sub(r"\s+", "", str(p[k])).lower()) for k in _IDENTIFYING if isinstance(p.get(k), str) and p[k]]
    if _norm_title(p.get("name")):
        keys.append((n.get("label"), "name", _norm_title(p.get("name"))))
    return keys


def _same(a: dict, b: dict) -> bool:
    """Two shared records are one when they share an identity key and state no different formula."""
    fa, fb = (a.get("props") or {}).get("formula"), (b.get("props") or {}).get("formula")
    return not (fa and fb and _norm_title(fa) != _norm_title(fb))


def _link_key(lk: dict) -> tuple:
    """A link's statement: its ends, its type and what it states besides its evidence. Two links of the same ends and
    type that state different things (two comparisons with different notes, a participant with and without its phase)
    are two statements, both kept."""
    said = {k: v for k, v in (lk.get("props") or {}).items() if k != "evidence"}
    return (lk.get("source"), lk.get("type"), lk.get("target"), dump_canonical(said))


def _namespace(parts: dict) -> str:
    gid = (parts["header"].get("graph") or {}).get("graph_id") or ""
    if "/graph/" not in gid:
        raise ScaleError("the folder's header names no graph_id <ns>/graph/<name>, so its namespace is unknown")
    return gid.split("/graph/", 1)[0]


def _rights_text(path: Path, sid: str, entry: dict) -> str:
    """The folder's rights.yaml with the source's entry added, its comments kept."""
    text = path.read_text(encoding="utf-8")
    block = dump_yaml({sid: entry}).rstrip("\n")
    block = "\n".join("  " + line for line in block.splitlines())
    if re.search(r"^sources: \{\}\s*$", text, re.M):
        return re.sub(r"^sources: \{\}\s*$", lambda m: "sources:\n" + block, text, count=1, flags=re.M).rstrip("\n") + "\n"
    tail = text.split("\nsources:\n", 1)
    if len(tail) == 2 and not re.search(r"^[^\s#]", tail[1], re.M):      # sources is the last key: append to it
        return text.rstrip("\n") + "\n" + block + "\n"
    data = load_yaml(path) or {}
    data.setdefault("sources", {})[sid] = entry
    return dump_yaml(data)


def _at_version(doc: dict, want: str | None, repo) -> dict:
    """The document at the folder's schema version: migrated up when it pins an older one; refused when it pins a
    newer one (moving the folder to it is a person's decision: scale graph migrate)."""
    from .pgraph_migrate import up_to
    return up_to(doc, want, repo, "the graph", "the folder")[0]


LEDGER = "contributors.yaml"
_LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")      # a GitHub login


# What is not a statement of the source's science: a record's provenance and the curator's bookkeeping.
_NOT_STATED = frozenset({"evidence", "origin", "locators", "status", "note", "as_reported", "missing_reason"})


def _stated(v) -> bool:
    if isinstance(v, dict) and "status" in v:
        return v["status"] != "not_reported"
    return v not in (None, "", [], {})


def triples(nodes: list[dict], links: list[dict]) -> int:
    """The evidence-backed statements a contribution adds, each one subject-predicate-object: every link between two
    records (but the REPORTED_IN that ties each record to its source), and every value a record or a link states (but
    its evidence, provenance, notes and a value not reported), counted only when that link or record cites evidence.
    A Source's bibliographic properties are not counted."""
    n = 0
    for r in [*(x for x in nodes if x.get("label") != "Source"), *(lk for lk in links if lk.get("type") != "REPORTED_IN")]:
        p = r.get("props") or {}
        if not p.get("evidence"):
            continue
        n += ("type" in r) + sum(1 for k, v in p.items() if k not in _NOT_STATED and _stated(v))
    return n


def completeness(doc: dict, spec: dict) -> float | None:
    """How complete a one-source graph is by the checklists it follows: the should items filled and the evidence
    patterns found, of those its records call for (None when they call for none)."""
    done = want = 0
    for r in pgraph_profiles.conformance(doc, spec)["profiles"].values():
        done += r["recommended"]["filled"] + r["evidence"]["found"]
        want += r["recommended"]["expected"] + r["evidence"]["expected"]
    return round(done / want, 3) if want else None


def props_count(nodes: list[dict], links: list[dict]) -> int:
    """The properties records and links carry, counted as the explorer counts them ("N nodes · N rels · N props"):
    every key of each one's ``props``."""
    return sum(len(r.get("props") or {}) for r in [*nodes, *links])


# How the leaderboard scores, in one place (published with it, so that everyone can see what counts). Each paper earns
# points of its own and a contributor's score is their sum: it never falls, and nobody else's contribution changes it.
# The square root makes a second paper worth more than the same facts padded onto the first. Changing the rules is a
# pull request.
PAPER_FACTS = 25                                   # the facts from which a paper earns the point for being added
FORMULA = "1 + √facts / 10 + completeness, summed over the papers"
SCORING = {
    "score": "the sum of the points of each paper you added: 1 + √facts / 10 + completeness. It only grows, and nobody "
             "else's contributions change it; ties are ranked by GitHub login",
    "1 point": f"for adding the paper, once it has at least {PAPER_FACTS} facts",
    "facts": "the statements the paper's part of the commons adds that cite evidence: each link between two records and "
             "each value a record or link states. 100 facts earn 1 point, 400 earn 2: a second paper counts for more "
             "than padding the first",
    "completeness": "how much of the domain checklist that applies to the paper is filled in, from 0 to 1 (0 when none "
                    "applies)",
    "example": "a paper with 225 facts and a completeness of 0.4 earns 1 + 1.5 + 0.4 = 2.9 points",
    "counted": "sources that are not free to read: one that is open access (any Creative Commons licence) or in the "
               "public domain (a patent, an old text) joins the commons but is not counted or listed here "
               "(rights.yaml says which is which)",
    "nodes, rels, props": "the records, the links between them and the properties they carry that your papers added, as "
                          "the explorer counts them: shown for size, not scored",
    "recent": "the last 90 days: the same points, of the contributions merged in that time",
}


def points(facts: int, complete: float | None) -> float:
    """One paper's points (``FORMULA``), to 4 decimals."""
    return round((1 if facts >= PAPER_FACTS else 0) + math.sqrt(facts) / 10 + (complete or 0), 4)


def contributions(folder: str | Path) -> list[dict]:
    """The folder's contributions as ``contributors.yaml`` lists them (none when it has no ledger)."""
    p = Path(folder) / LEDGER
    return list((load_yaml(p) or {}).get("contributions") or []) if p.exists() else []


def _names(folder: Path, slug: str) -> dict:
    """What a contributed source is called and where it is, from its Source record: ``{title, ref, url}``, the title as
    the paper prints it (the slug when the part is missing or untitled), ``ref`` its DOI or patent number and ``url`` the
    page it opens; without a DOI or a web address, only the title."""
    part = folder / graphparts.part_path(folder, f"sources/{slug}.json")
    nodes = (json.loads(part.read_text(encoding="utf-8")).get("nodes") or []) if part.is_file() else []
    src = next((n for n in nodes if n.get("label") == "Source" and str(n.get("id")).rsplit("/", 1)[-1] == slug), {})
    p = src.get("props") or {}
    out = {"title": html.unescape(str(p.get("title") or slug))}
    if doi := rights.doi_of(src):
        return {**out, "ref": doi, "url": f"https://doi.org/{doi}"}
    url = str(p.get("url") or "")
    if url.startswith(("https://", "http://")):
        out.update(ref=str((p.get("identifiers") or {}).get("patent") or url.split("/")[2]), url=url)
    return out


def _counts(folder: Path, c: dict) -> tuple[int, int, int, int]:
    """A contribution's nodes, rels, props and facts (its ``triples``): as the ledger records them; a row written
    before the ledger kept ``props`` or ``triples`` has them counted from its part (``sources/<slug>.json`` in the
    folder's layout), which no later contribution changes."""
    nodes, rels, kept = int(c.get("records") or 0), int(c.get("links") or 0), (c.get("props"), c.get("triples"))
    if None in kept:
        part = folder / graphparts.part_path(folder, f"sources/{c['source']}.json")
        doc = json.loads(part.read_text(encoding="utf-8")) if part.is_file() else {}
        of = doc.get("nodes") or [], doc.get("links") or []
        kept = tuple(f(*of) if k is None else k for k, f in zip(kept, (props_count, triples)))
    return nodes, rels, int(kept[0]), int(kept[1])


def _open_sources(folder: Path) -> set[str]:
    """The slugs of the folder's sources that are open access or in the public domain, by its ``rights.yaml``."""
    p = folder / rights.RIGHTS_FILE
    entries = rights.load_rights(p) if p.is_file() else {}
    return {sid.rsplit("/", 1)[-1] for sid, e in entries.items() if rights.openly_available(e)}


def leaderboard(folder: str | Path, since: str | None = None) -> list[dict]:
    """The contributors ranked by score, the sum of their papers' ``points``, then by login:
    ``[{rank, github, score, nodes, rels, props, first, last, contributions: [{source, title, ref, url, added,
    nodes, rels, props, facts, completeness, score}]}]`` (``ref`` and ``url`` when the source has a DOI or a web address). A source that is open access or
    in the public domain is not counted, and a contributor of only such sources is not on the board
    (``rights.openly_available``). ``since`` (a day) keeps only the contributions merged from that day on (the recent board)."""
    folder = Path(folder)
    by: dict[str, dict] = {}
    free = _open_sources(folder)
    for c in contributions(folder):
        if str(c["source"]) in free:
            continue
        if since and str(c["added"]) < since:
            continue
        g = by.setdefault(str(c["github"]).lower(), {"github": str(c["github"]), "score": 0, "nodes": 0, "rels": 0,
                                                    "props": 0, "first": str(c["added"]), "last": str(c["added"]),
                                                    "contributions": []})
        n, r, p, facts = _counts(folder, c)
        done = c.get("completeness")
        g["contributions"].append({"source": str(c["source"]), **_names(folder, str(c["source"])), "added": str(c["added"]), "nodes": n, "rels": r,
                                   "props": p, "facts": facts, "completeness": done, "score": points(facts, done)})
        g["nodes"] += n
        g["rels"] += r
        g["props"] += p
        g["first"], g["last"] = min(g["first"], str(c["added"])), max(g["last"], str(c["added"]))
    for g in by.values():
        g["score"] = round(sum(x["score"] for x in g["contributions"]), 4)
        g["contributions"].sort(key=lambda x: (-x["score"], x["source"]))
    ranked = sorted(by.values(), key=lambda g: (-g["score"], g["github"].lower(), g["github"]))
    return [{"rank": i + 1, **g} for i, g in enumerate(ranked)]


def boards(folder: str | Path, today: str | None = None) -> dict:
    """The leaderboard as the site and the service publish it: all time and the last 90 days, with ``SCORING`` and
    ``FORMULA``."""
    day = _dt.date.fromisoformat(today) if today else _dt.date.today()
    return {"scoring": SCORING, "formula": FORMULA, "contributors": leaderboard(folder),
            "recent": leaderboard(folder, since=(day - _dt.timedelta(days=90)).isoformat())}


def _ledger_text(folder: Path, contributor: str, slug: str, on: str, records: dict) -> str:
    if not _LOGIN.match(contributor):
        raise ScaleError(f"{contributor!r} is not a GitHub login")
    rows = contributions(folder) + [{"github": contributor, "source": slug, "added": on,
                                     "records": records["nodes"], "links": records["links"],
                                     "props": records["props"], "triples": records["triples"], "completeness": records["completeness"]}]
    head = ("# Who contributed each source of this folder, one entry per contribution, added by the pull request that\n"
            "# adds the source (tools/commons.py). The site's leaderboard ranks contributors from it.\n")
    return head + dump_yaml({"contributions": rows})


def _unstewarded(r: dict) -> dict:
    """A public record as the commons holds it: without the project and institutions its own stewardship named (who
    kept it before, a graph it was merged into on the way, whose records the commons does not hold); the commons'
    header names its own, and the record stays public. A stewardship left with nothing but public access goes."""
    props = r.get("props")
    st = props.get("stewardship") if isinstance(props, dict) else None
    if not isinstance(st, dict) or not ({"project", "contributed_by"} & set(st)):
        return r
    rest = {k: v for k, v in st.items() if k not in ("project", "contributed_by")}
    props = {k: v for k, v in props.items() if k != "stewardship"}
    return {**r, "props": {**props, "stewardship": rest} if rest and rest != {"access": "public"} else props}


def contribute(doc: dict, folder: str | Path, entry: dict, repo: str | Path | None = None,
               contributor: str | None = None, on: str | None = None) -> dict:
    """The files that add a one-source graph to a parts folder (module docstring), or the matches that show it is
    there already: ``{"already": [...]}`` or ``{"source": id, "slug": s, "files": {relative path: text}, ...}``.
    A graph whose header or records are not public is refused: its records would take the commons' public header."""
    from .audience import payload_levels
    closed = sorted(payload_levels(doc) - {"public"})
    if closed:
        raise ScaleError(f"the graph holds records whose access is {', '.join(closed)}: only a public graph is "
                         "contributed to a public commons (clear it with its project first, then set access: public)")
    folder = Path(folder)
    parts = graphparts.read_parts(folder)
    hits = find(doc, parts, folder)
    if hits:
        return {"already": hits, "files": {}}
    if not isinstance(entry, dict) or entry.get("class") not in rights.CLASSES:
        raise ScaleError("give the source's rights entry (class, licence, basis), as its rights.yaml holds it")
    ns = _namespace(parts)
    doc = _at_version(doc, (parts["header"].get("graph") or {}).get("schema_version"), repo)
    src = sources_of(doc)[0]
    old_ns, given = src["id"].split("/source/", 1)
    # the part's file name: the slug as it is, or made one (a DOI's parentheses, capitals: lower-case letters, digits,
    # . _ -), its records' ids following it
    slug = re.sub(r"[^a-z0-9._-]+", "-", given.lower()).lstrip("._-").rstrip("-")
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", slug):
        raise ScaleError(f"the source's slug {given!r} makes no file name (lower-case letters, digits, . _ -)")
    if slug in parts["sources"]:
        raise ScaleError(f"{graphparts.part_path(folder, f'sources/{slug}.json')} exists but holds another source; "
                         "rename the contribution's slug")
    head = (doc.get("graph") or {}).get("stewardship") or {}
    drop = {head.get("project"), *(head.get("contributed_by") or [])} - {None}
    ids = {}

    def moved_id(rid: str) -> str:                  # into the folder's namespace, under the part's slug
        rest = rid[len(old_ns):]
        return ns + (f"/{slug}/{rest[len(given) + 2:]}" if rest.startswith(f"/{given}/") else rest)
    for n in doc["nodes"]:
        if n["id"] in drop:
            continue
        if n["id"] == src["id"]:
            ids[n["id"]] = f"{ns}/source/{slug}"
        elif n["id"].startswith(old_ns + "/"):
            ids[n["id"]] = moved_id(n["id"])
    for lk in doc["links"]:
        if lk["id"].startswith(old_ns + "/"):
            ids[lk["id"]] = moved_id(lk["id"])
    moved = _rename({"nodes": [_unstewarded(n) for n in doc["nodes"] if n["id"] not in drop],
                     "links": [_unstewarded(lk) for lk in doc["links"] if lk["source"] not in drop and lk["target"] not in drop]},
                    ids)
    sid = ids[src["id"]]
    # the licence rule of catal-commons, whatever route brought the source (rights.commons_rights): an open source
    # keeps its quotes only under CC BY, else it is taken as in copyright
    entry = rights.commons_rights({k: v for k, v in entry.items() if k in ("class", "licence", "basis", "text_chars")})
    rpath = folder / "rights.yaml"
    rights_text = _rights_text(rpath, sid, entry)
    data = load_yaml(rpath) or {}
    limits = data.get("limits") or {}
    every = {**rights.load_rights(rpath), sid: {**{k: v for k, v in limits.items()}, **entry}}
    header = parts["header"]
    capped, _ = rights.cap({**header, **moved}, every)
    one = graphparts.split(capped)
    shared = copy.deepcopy(parts["shared"])
    have = {n["id"]: n for n in shared["nodes"]}
    known = {}
    for n in shared["nodes"]:
        for k in _identity(n):
            known.setdefault(k, n)
    same = {}                                       # a new shared record that the folder holds under another id
    for n in one["shared"]["nodes"]:
        if n["id"] not in have:
            hit = next((known[k] for k in _identity(n) if k in known and _same(known[k], n)), None)
            if hit is not None:
                same[n["id"]] = hit["id"]
    one = _rename(one, same)                         # its references, and its own id, now name the folder's record
    new_part = one["sources"][slug]
    gained, conflicts, repeated_values, new_values = [], [], 0, []
    for n in one["shared"]["nodes"]:
        if n["id"] in have:
            held = have[n["id"]].setdefault("props", {})
            ev = held.setdefault("evidence", [])
            add = [e for e in (n.get("props") or {}).get("evidence") or [] if e not in ev]
            for k, v in (n.get("props") or {}).items():
                if k in _NOT_STATED or not _stated(v):
                    continue
                if k not in held or not _stated(held[k]):
                    held[k] = v
                    new_values.append(n["id"])
                elif held[k] == v:
                    repeated_values += 1
                else:
                    conflicts.append({"record": n["id"], "property": k, "held": held[k], "given": v})
            if add:
                ev.extend(add)
                gained.append(n["id"])
        else:
            shared["nodes"].append(n)
    held_links = {_link_key(lk): lk for lk in shared["links"]}
    repeated_links, part_links, new_shared_links = 0, {}, []

    def repeat(kept: dict, lk: dict) -> None:       # the same ends and type: its evidence goes to the link kept
        ev = kept.setdefault("props", {}).setdefault("evidence", [])
        ev.extend(e for e in (lk.get("props") or {}).get("evidence") or [] if e not in ev)
    for lk in one["shared"]["links"]:
        k = _link_key(lk)
        if k in held_links:
            repeat(held_links[k], lk)
            repeated_links += 1
        else:
            held_links[k] = lk
            shared["links"].append(lk)
            new_shared_links.append(lk)
    for lk in new_part["links"]:
        k = _link_key(lk)
        if k in part_links:
            repeat(part_links[k], lk)
            repeated_links += 1
        else:
            part_links[k] = lk
    new_part = {**new_part, "links": list(part_links.values())}
    merged = {**parts, "shared": shared, "sources": {**parts["sources"], slug: new_part}}
    built = graphparts.build(merged)
    spec = pgraph.load_spec(pgraph.spec_for(repo, header["graph"].get("schema_version"), None, built))
    rep = pgraph.validate(built, spec)
    held = rights.report(built, every)
    if rep.errors or not held["ok"]:
        raise ScaleError("the commons would not validate with this source: "
                         + "; ".join(f"{e['record']}: {e['message']}" for e in rep.errors[:8])
                         + ("" if held["ok"] else f"; quotes beyond the cap: {held['violations'][:3]}"))
    added = [n["id"] for n in one["shared"]["nodes"] if n["id"] not in have]
    mine = [ev for _, _, _, ev in rights.items(built) if ev.get("source") == sid]     # the source's evidence, capped
    new_shared = [n for n in one["shared"]["nodes"] if n["id"] not in have]
    records = {"nodes": len(new_part["nodes"]), "links": len(new_part["links"]),
               "props": props_count(new_part["nodes"], new_part["links"]),
               "triples": triples(new_part["nodes"] + new_shared, new_part["links"] + new_shared_links)
               + len(new_values),
               "completeness": completeness(doc, spec)}
    repeats = {"records": [{"given": a, "held": b} for a, b in sorted(same.items())], "links": repeated_links,
               "values": repeated_values}
    files = {graphparts.part_path(folder, f"{graphparts.SOURCES}/{slug}.json"): dump_canonical(graphparts._sorted(new_part)),
             graphparts.part_path(folder, graphparts.SHARED): dump_canonical(graphparts._sorted(shared)),
             "rights.yaml": rights_text}
    if contributor:
        if not on:
            raise ScaleError("give the day of a credited contribution (on)")
        files[LEDGER] = _ledger_text(folder, contributor, slug, on, records)
    return {"source": sid, "slug": slug, "class": entry["class"], "files": files, "records": records,
            "shared_added": added, "shared_with_new_evidence": gained, "repeats": repeats, "conflicts": conflicts,
            "quotes": {"kept": sum(1 for ev in mine if any(isinstance(ev.get(f), str) and ev[f] for f in rights.TEXT_FIELDS)),
                       "withheld": sum(1 for ev in mine if rights.withheld(ev))},
            "warnings": len(rep.warnings)}


def write(result: dict, folder: str | Path) -> list[str]:
    folder = Path(folder)
    for rel, text in result["files"].items():
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_text(text, encoding="utf-8")
    return sorted(result["files"])
