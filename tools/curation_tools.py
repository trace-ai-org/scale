"""The tools a model curates one source with, by the curate-corpus skill: one set for every place that runs the loop.

The web service (``service/scaleweb/agent.py``) and the graph explorer, which runs this module in the browser with a
reader's own API key (``site/worker.js``), give the model the same tools over a ``scale source start`` folder: the
page texts, the schema, the working graph (read, write, remove) and ``scale source check --derive-links``, until it
calls ``done``. Each tool's definition is vendor-neutral JSON Schema; the caller turns it into its provider's format.

Evidence is quoted either way: the model writes a verbatim ``quote``, or reads the pages with ``sentences`` (each
sentence numbered ``7.3``, ``S12.4``; ``scale.sentences``) and cites one by ``sentence``, and ``upsert`` fills the
quote from it (within the source's quote cap, narrowed around a value's number given as ``around``) and its page.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import curate, layout, rights, sentences
from .api import ScaleToolkit
from .util import find_repo_root, load_doc, write_canonical

STOP = "done"                  # the tool that ends the loop; its input is the curator's summary


def skill(repo: Path, name: str) -> str:
    """A skill's procedure, without its front matter."""
    text = (Path(repo) / layout.SKILLS / name / "SKILL.md").read_text(encoding="utf-8")
    return re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)


def _tool(name: str, description: str, properties: dict | None = None, required: list[str] | None = None) -> dict:
    return {"name": name, "description": description,
            "input_schema": {"type": "object", "properties": properties or {}, "required": required or []}}


def short_check(res: dict) -> dict:
    """``scale source check`` cut to what a model acts on: the first 40 errors and 20 warnings."""
    out = {k: res[k] for k in ("ok", "records", "quotes_checked_against_text", "gaps", "cap") if k in res}
    out["errors"] = res.get("errors", [])[:40]
    out["warnings"] = res.get("warnings", [])[:20]
    if len(res.get("errors", [])) > 40:
        out["errors_not_shown"] = len(res["errors"]) - 40
    uncovered = (res.get("coverage") or {}).get("uncovered") or []
    if uncovered:       # kept apart, so that other warnings never push them out
        out["uncovered_figures_and_tables"] = [f"{u.get('label') or u.get('key')} (p. {u.get('page')}, "
                                               f"{u.get('drawn')}): no value cites it and no gap explains it"
                                               for u in uncovered[:40]]
    return out


class CurationTools:
    """The tools over one ``scale source start`` folder, their definitions, the system prompt and the first message."""

    def __init__(self, folder: Path, repo: Path | None = None, where: str = "a web service"):
        self.folder = Path(folder)
        self.repo = Path(repo) if repo else find_repo_root()
        self.where = where
        self.info = load_doc(self.folder / "source.json")
        self.gpath = self.folder / f"{self.info['slug']}.graph.json"
        self.fixed = {n["id"] for n in load_doc(self.gpath)["nodes"]}   # the Source, steward and project it starts with
        self.kit = ScaleToolkit(workspace=self.folder, repo=self.repo)

    # -- the tools
    def _text(self) -> str | None:
        texts = sorted((self.folder / "work" / "texts").glob("*.txt"))
        return texts[0].read_text(encoding="utf-8") if texts else None

    def index(self) -> sentences.SentenceIndex:
        """The sentence index of the page texts, rebuilt when they change."""
        text = self._text() or ""
        if getattr(self, "_index", None) is None or self._index[0] != text:
            self._index = (text, sentences.SentenceIndex(text))
        return self._index[1]

    #: supplementary pages up to this length follow the last page; more are read a few at a time (supplementary: true)
    FOLLOW_CHARS = 40_000

    def supplementary(self) -> dict[int, str]:
        """The supplementary pages (S1 …) of the page texts, by number."""
        chunks = re.split(r"^\[page S(\d+)\]\n", self._text() or "", flags=re.M)[1:]
        return {int(chunks[i]): chunks[i + 1] for i in range(0, len(chunks), 2)}

    def supplementary_pages(self, first: int, last: int, by_sentence: bool = False) -> str:
        have = self.supplementary()
        keep = [n for n in sorted(have) if first <= n <= last]
        if not keep:
            return (f"no supplementary pages S{first}-S{last}; the source has S{min(have)}-S{max(have)}" if have
                    else "the source has no supplementary pages")
        if by_sentence:
            return self.index().render([f"S{n}" for n in keep])
        return "".join(f"[page S{n}]\n{have[n]}" for n in keep)

    def _later(self) -> str:
        """What stands for the supplementary pages after the last page when they are too long to follow it; else ''."""
        have = self.supplementary()
        if sum(len(t) for t in have.values()) <= self.FOLLOW_CHARS:
            return ""
        return (f"(Supplementary pages S1-S{max(have)} are not shown here: read them a few at a time with "
                "supplementary: true.)\n")

    def pages(self, first: int, last: int, by_sentence: bool = False) -> str:
        text = self._text()
        if text is None:
            return "no page texts: the source had no readable text"
        if by_sentence:
            return self.sentence_pages(first, last)
        later = self._later()
        if later:
            text = re.split(r"^\[page S\d+\]\n", text, maxsplit=1, flags=re.M)[0] + later
        chunks = re.split(r"^\[page (\d+)\]\n", text, flags=re.M)[1:]
        pages = {int(chunks[i]): chunks[i + 1] for i in range(0, len(chunks), 2)}
        keep = [f"[page {p}]\n{pages[p]}" for p in sorted(pages) if first <= p <= last]
        return "".join(keep) or f"no pages {first}-{last}; the source has pages {min(pages)}-{max(pages)}"

    def sentence_pages(self, first: int, last: int) -> str:
        """Pages first to last split into numbered sentences; the supplementary pages (S1 …) follow the last page,
        as they do in the page texts."""
        ix = self.index()
        main = [p for p in ix.order if p.isdigit()]
        if not main:
            return "no page texts: the source had no readable text"
        keep = [p for p in main if first <= int(p) <= last]
        at_end = last >= max(int(p) for p in main)
        later = self._later() if at_end else ""
        if at_end and not later:
            keep += [p for p in ix.order if not p.isdigit()]
        if not keep:
            return f"no pages {first}-{last}; the source has pages {main[0]}-{main[-1]}"
        return ix.render(keep) + later

    def page_count(self) -> int:
        return self.info.get("read", {}).get("pages") or len(re.findall(r"^\[page \d+\]$", self.pages(0, 10**6), re.M))

    def quote_sentences(self, recs: list[dict]) -> list[dict]:
        """Fill the quote and page locator of each evidence item that cites ``sentence`` instead of a quote, in
        place; every problem is raised together, so that nothing is written until the model fixes them."""
        filled, errors = [], []
        sid = self.info["source_id"]
        caps = rights.load_rights(self.folder / "rights.yaml") if (self.folder / "rights.yaml").is_file() else {}

        def walk(o, rid):
            if isinstance(o, dict):
                for k, v in o.items():
                    if k == "evidence" and isinstance(v, list):
                        for ev in v:
                            if isinstance(ev, dict) and "sentence" in ev:
                                one(ev, rid)
                    walk(v, rid)
            elif isinstance(o, list):
                for v in o:
                    walk(v, rid)

        def one(ev, rid):
            ids, around = ev.get("sentence"), ev.get("around")
            if ev.get("quote"):
                errors.append(f"{rid}: an evidence item gives a quote or a sentence, not both")
                return
            src = ev.get("source") or sid
            if src != sid:
                errors.append(f"{rid}: sentence ids name sentences of this source's page texts ({sid}), not {src}")
                return
            try:
                got = sentences.evidence_quote(self.index(), ids, around,
                                               rights.item_limit(rights.source_rights(caps, src)))
            except ValueError as e:
                errors.append(f"{rid}: {e}")
                return
            page = sentences.page_label(got["page"])
            loc = str(ev.get("locator") or "").strip()
            named = re.match(r"p\.\s*(S?\d+)(?![\w.])", loc)
            if named and named.group(1) != got["page"]:
                errors.append(f"{rid}: the locator names page {named.group(1)}, but sentence {ids} is on page "
                              f"{got['page']}")
                return
            del ev["sentence"]
            ev.pop("around", None)
            ev.setdefault("source", src)
            ev.setdefault("kind", "text")
            ev["locator"] = loc if re.match(rf"{re.escape(page)}(?![\w.])", loc) else \
                (f"{page}, {loc}" if loc else page)
            if got["quote"] is not None:
                ev["quote"] = got["quote"]
            filled.append({"record": rid, "sentence": ids, "locator": ev["locator"], "quote": got["quote"],
                           **({"notes": got["notes"]} if got["notes"] else {})})

        for r in recs:
            if isinstance(r, dict):
                walk(r.get("props"), r.get("id"))
        if errors:
            raise ValueError("nothing was written: " + "; ".join(errors))
        return filled

    #: what the model may add to the Source record: what identifies the source (tools/commons.py matches a source by its
    #: DOI, identifiers, file digest, or title with year) and where it was published; only what the schema declares on a
    #: Source (it declares no authors or publisher there: they are AUTHORED_BY links), or the check would refuse the graph
    SOURCE_FILLABLE = ("doi", "title", "name", "year", "venue", "identifiers", "published_on")

    def _source(self, doc: dict, r: dict) -> dict:
        """An upsert of the Source: its props merged into the record kept, and only the fields of SOURCE_FILLABLE; a
        DOI, identifier or digest already recorded is never changed, nor a title the start resolved (from the DOI);
        a title that was only the file's slug may be replaced."""
        old = next(n for n in doc["nodes"] if n["id"] == r["id"])
        have, new = dict(old.get("props") or {}), dict(r.get("props") or {})
        slugged = have.get("title") == r["id"].rsplit("/", 1)[-1]
        for k, v in new.items():
            if k not in self.SOURCE_FILLABLE or v in (None, "", [], {}):
                continue
            if k in ("title", "name") and have.get(k) and not slugged:
                continue
            if k in ("doi", "year", "identifiers") and have.get(k):
                continue
            if k == "doi":
                v = curate.normalize_doi(str(v))           # not a DOI: an error the model sees, nothing written
            have[k] = v
        return {**old, "props": have}

    def upsert(self, nodes: list[dict], links: list[dict]) -> dict:
        filled = self.quote_sentences([*(nodes or []), *(links or [])])
        doc = load_doc(self.gpath)
        sources = {n["id"] for n in doc["nodes"] if n.get("label") == "Source" and n["id"] in self.fixed}
        nodes = [self._source(doc, r) if isinstance(r, dict) and r.get("id") in sources else r for r in nodes or []]
        for key, recs in (("nodes", nodes), ("links", links)):
            have = {r["id"]: i for i, r in enumerate(doc[key])}
            for r in recs or []:
                if not isinstance(r, dict) or not r.get("id"):
                    raise ValueError(f"every {key[:-1]} needs an id")
                if r["id"] in have:
                    doc[key][have[r["id"]]] = r
                else:
                    have[r["id"]] = len(doc[key])
                    doc[key].append(r)
        write_canonical(self.gpath, doc)
        return {"nodes": len(doc["nodes"]), "links": len(doc["links"]), **({"quotes": filled} if filled else {})}

    def remove(self, ids: list[str]) -> dict:
        doc = load_doc(self.gpath)
        gone = set(ids) - self.fixed
        doc["nodes"] = [n for n in doc["nodes"] if n["id"] not in gone]
        doc["links"] = [e for e in doc["links"]
                        if e["id"] not in gone and e["source"] not in gone and e["target"] not in gone]
        write_canonical(self.gpath, doc)
        return {"removed": sorted(gone), "kept": sorted(set(ids) & self.fixed), "nodes": len(doc["nodes"]),
                "links": len(doc["links"])}

    def summary(self) -> dict:
        doc = load_doc(self.gpath)
        by: dict[str, list[str]] = {}
        for n in doc["nodes"]:
            by.setdefault(n["label"], []).append(n["id"])
        types: dict[str, int] = {}
        for e in doc["links"]:
            types[e["type"]] = types.get(e["type"], 0) + 1
        return {"graph": doc["graph"], "nodes_by_label": by, "links_by_type": types}

    def check(self) -> dict:
        return short_check(curate.check(self.folder, self.repo, derive_links=True))

    def graph(self) -> dict:
        return load_doc(self.gpath)

    # -- what the model is given
    def definitions(self) -> list[dict]:
        prefix = self.info["source_id"].replace("/source/", "/")
        return [
            _tool("read_pages", "The source's page texts, pages first to last (inclusive); supplementary pages (S1 …) "
                  "follow the last page when they are short, and with supplementary: true, first and last count them "
                  "(1 is S1). Quote evidence verbatim from them. With sentences: true each sentence is "
                  "given on a line of its own after its id (7.3 is the third sentence of page 7, S12.4 the fourth of "
                  "supplementary page 12), which an evidence item can cite instead of writing the quote.",
                  {"first": {"type": "integer"}, "last": {"type": "integer"},
                   "sentences": {"type": "boolean", "description": "number the sentences (default false)"},
                   "supplementary": {"type": "boolean", "description": "read supplementary pages S<first> to S<last> "
                                     "(default false)"}},
                  ["first", "last"]),
            _tool("describe", "The schema: labels and edge types with their properties and the catalysis checklist "
                  "(scale describe). No names: an overview of every label and edge type.",
                  {"names": {"type": "array", "items": {"type": "string"}}}),
            _tool("graph_summary", "The working graph's header, its node ids by label and its link counts by type."),
            _tool("get_records", "Records of the working graph by id, in full.",
                  {"ids": {"type": "array", "items": {"type": "string"}}}, ["ids"]),
            _tool("upsert", "Add records to the working graph, or replace those with the same id. Nodes are "
                  "{id, label, props}; links are {id, type, source, target, props}. Ids start with the source's "
                  f"prefix ({prefix}/…) unless they are shared records. An evidence item may give sentence (an id "
                  "from read_pages with sentences, \"7.3\", or a list of consecutive ids of one page) instead of "
                  "quote: the quote is filled with that text (within the source's quote cap) and the locator starts "
                  "with its page. For a value add around (the number as recorded) to quote only the part of the "
                  "sentence where it is printed; where it is not printed there the whole sentence is quoted and the "
                  "result says so. An unknown id is an error and nothing is written.",
                  {"nodes": {"type": "array", "items": {"type": "object"}},
                   "links": {"type": "array", "items": {"type": "object"}}}),
            _tool("remove", "Remove records (and the links touching them) by id. The Source, steward and project stay.",
                  {"ids": {"type": "array", "items": {"type": "string"}}}, ["ids"]),
            _tool("check", "scale source check --derive-links: the graph valid under its schema, every quote found in "
                  "the page texts, conformance, gaps and the copyright cap. Run it after writing and fix every error."),
            _tool(STOP, "Finish: the graph checks without error and holds what the source reports. Say what was "
                  "curated, what was left out and why, and give the graph a concise title (a few words naming the "
                  "system and what the source shows, at most 60 characters).",
                  {"summary": {"type": "string"}, "title": {"type": "string"}}, ["summary"]),
        ]

    def call(self, name: str, a: dict):
        """Run one tool; an unknown name or a bad input raises, and the caller hands the error to the model."""
        a = a or {}
        if name == "read_pages":
            read = self.supplementary_pages if a.get("supplementary") else self.pages
            return read(int(a["first"]), int(a["last"]), bool(a.get("sentences")))
        if name == "describe":
            return self.kit.call("describe", {"names": a.get("names") or [], "domain": "catalysis"})
        if name == "graph_summary":
            return self.summary()
        if name == "get_records":
            doc, want = load_doc(self.gpath), set(a.get("ids") or [])
            return [r for r in doc["nodes"] + doc["links"] if r["id"] in want]
        if name == "upsert":
            return self.upsert(a.get("nodes") or [], a.get("links") or [])
        if name == "remove":
            return self.remove(a.get("ids") or [])
        if name == "check":
            return self.check()
        raise ValueError(f"unknown tool {name}")

    def system(self) -> str:
        return (skill(self.repo, "curate-corpus") + f"\n\n# Working here\n\nYou curate in {self.where}, through the "
                "tools given (no shell; the scale commands named above are run for you: `check` is `scale source "
                "check --derive-links`). Read every page before you finish. Write records with `upsert`, run `check` "
                "and fix what it reports, then call `done`.")

    def first(self) -> str:
        have = self.supplementary()
        names = list(dict.fromkeys(m for t in have.values() for m in re.findall(r"\ASupporting information file: (.+)", t)))
        more = (f" Its supporting information follows as supplementary pages S1-S{max(have)} ({'; '.join(names)}): read "
                "them too. What they report belongs to this source's record, cited by its page (p. S3)." if have else "")
        return ((self.folder / "BRIEF.md").read_text(encoding="utf-8")
                + f"\n\nThe source has {self.page_count()} pages of text.{more}")


def as_json(obj) -> str:
    """A tool result as the model reads it: text as it is, anything else as JSON."""
    return obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, default=str)
