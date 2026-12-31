"""First curation of one source by a fixed sequence of model calls writing lines (no agent loop, no tool calls).

    python -m scale.curate_lines <folder> --model <id> [--base-url <.../v1> --key-env VAR] [--workers 4]
    curate(folder, model)                  # model: any callable messages -> text

Code does the reading and the checking; the model writes lines (:mod:`scale.lines`):

1. **Context, in code.** The page texts as numbered sentences, the document map's tables with numbered rows, a card
   of the schema's labels, properties and links, and the line format with what is not a value
   (``skills/curate-corpus/references/lines.md``).
2. **Registry (one call).** Every record of the source as a record line (id, label, evidence, name and the other
   properties its label requires), under the section that will describe it. It is compiled at once; its problems,
   and a required property it lacks, go back to the model with their lines.
3. **Sections (one call each, in parallel).** Each section writes the properties, values and links of its records
   (:data:`SECTIONS`, named by what a source reports, not by one field's kind of test). The vector figures of the
   document map are read from their drawings first (:mod:`scale.figurerows`); the figures section records their
   points with the point as evidence (``@fig2b:s1.m3``), and the compiler checks each number against the reading. A
   figure the map could not place, a raster figure and a panel that cannot be calibrated are named in the summary
   (``figures_not_read``). Those panels are cropped for a reading by eye (:mod:`scale.rasterfigure`): a figure
   reader model reads each twice on its own (``--figure-reader-model``), or a reader writes the readings before
   the run; a point both readings agree on is cited like a vector point, and the rest is listed as unconfirmed.
4. **Fix (a call per section with problems).** Everything is compiled into one build; each section's problems go back
   with its numbered lines, and the section comes back whole. At most ``fix_rounds`` rounds.
4b. **Completeness (``more_parts`` calls).** Code lists each sentence that prints a number no recorded value cites
   from it; the model writes the lines of those that are facts of this work, fixed in the same rounds.
4c. **Checker (one call per 60 values, another model when given).** It reads each value against the sentences it
   cites and names the wrong ones; each goes back to the section that wrote it, which is fixed once more.
5. **Write, in code.** A section that still has problems, or whose call failed, is left out, and the rest is written
   (:meth:`scale.build.Builder.write`), then checked (``scale source check --derive-links``). Nothing is repaired:
   what is left out, and the check's errors, are in the summary for a person or a later pass.

The lines, each call's messages and answer, and the summary go to ``work/lines/``. The model sees the source's text:
use an endpoint the source's rights allow.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from . import curate, docmap, figurerows, pgraph, rasterfigure
from .build import Builder
from .lines import compile_lines, expand, split_top
from .sentences import numbers

Model = Callable[[list[dict]], str]


class CallFailed(RuntimeError):
    """A model call that gave no answer (an error, or no text): its section is left out and named."""

SECTIONS = {
    "materials": "the chemical species, materials, catalysts (with their components), catalyst samples and their "
                 "preparations, step by step with amounts, temperatures, times and atmospheres as values",
    "characterization": "every characterization of a sample, with the instrument when named and the results it "
                        "reports (as result values with their Variables), and the catalyst states it determines",
    "tests": "every catalytic test the source itself ran (in a review: each cited study it reports results of), of "
             "whatever kind (thermal, electrochemical, photochemical, plasma), with its reactor or cell, feed, catalyst "
             "sample and all its stated conditions",
    "results": "the results of those tests (conversions, selectivities, yields, rates, efficiencies, stabilities) as "
               "result values with their Variables and targets, from the text, and from each table with cells as one "
               "TABLE line per block of rows that share their records (the code reads every cell; you name the "
               "rows, the records and what each column measures, by the column's [number] in the header). In a "
               "research paper a row that reports another work (a reference in the row) is not this source's result: "
               "leave it out; in a review it goes on that cited study's record",
    "computations": "every computation or model the source itself ran (DFT, molecular dynamics, microkinetic or "
                    "continuum models, techno-economic or life-cycle analyses), with its method and settings, and "
                    "its computed results (energies, barriers, rates, costs) as result values with their Variables",
    "claims": "the source's claims and hypotheses in your own words, each linked to the tests and results that "
              "support it",
    "figures": "the values plotted in the figures read below from their drawings: each data series as ONE `SERIES` "
               "line on the record it belongs to (the caption and the legend say which series is which sample or "
               "condition), with the Variables they need; never write a figure's points one by one; a figure not "
               "read is left out; in a review a figure reproduced from a cited work goes on that work's record",
}
WHOSE = ("# Whose results\n\nA research paper's records are the tests, characterizations and computations it ran "
         "itself; values of other works it only compares with (a sentence or a table row citing a reference) are "
         "left out. A review (its results are mostly other works', cited by reference) is curated for what it "
         "reports: each cited study whose results it gives (in a table row, a reproduced figure or a sentence) is a "
         "record of its own, a test, characterization or computation named with \"(cited from ref. [N])\", holding "
         "the values the review prints or plots for that study. A review is never left without results because "
         "they are second-hand.")
CARD_LABELS = ["ChemicalSpecies", "Material", "Catalyst", "CatalystSample", "Preparation", "ProcedureStep",
               "Characterization", "CatalystState", "Instrument", "CatalyticTest", "Reactor", "Feed", "Reaction",
               "ElectrochemicalCell", "Electrode", "Electrolyte", "Variable", "Analysis", "Computation", "Model",
               "StructureModel", "Claim", "Hypothesis"]
SECTION = re.compile(r"^##\s*(\w+)\s*$")


# ------------------------------------------------------------------------------------------------ context, in code
PAGE_CAP = 200            # sentences of one page shown (a supplementary spreadsheet page can hold thousands of rows)


def numeric_share(text: str) -> float:
    """The share of a text's words that are numbers."""
    toks = [t for t in text.split() if re.search(r"\w", t)]
    return sum(bool(re.fullmatch(r"[-+−]?\d[\d.,eE+−-]*%?", t)) for t in toks) / max(len(toks), 1)


def data_listing(text: str, min_chars: int = 15000) -> bool:
    """A long page whose words are mostly numbers: a printed data listing, not prose or a table."""
    return len(text) >= min_chars and numeric_share(text) >= 0.6


def paper_text(builder: Builder, cap: int = PAGE_CAP) -> str:
    ix = builder.tools.index()
    out = []
    for page in ix.order:
        ids = ix.ids(page)
        whole = " ".join(ix.get(sid) for sid in ids)
        if data_listing(whole):
            out.append(f"[page {page}] (a data listing of {len(whole) // 1000}k characters, left out)")
            continue
        out += [f"{sid} {ix.get(sid)}" for sid in ids[:cap]]
        if len(ids) > cap:
            out.append(f"[{len(ids) - cap} more rows of this page are not shown]")
    return "\n".join(out)


def tables_text(folder: Path) -> str:
    m = docmap.load(folder) or {}
    out = []
    for t in m.get("tables") or []:
        segs = [s for s in t.get("segments") or [] if (folder / s.get("tsv", "")).is_file()]
        if not segs:
            continue
        rows = [r.split("\t") for s in segs for r in (folder / s["tsv"]).read_text(encoding="utf-8").splitlines()]
        out.append(f"### {t['key']}: {t.get('label') or ''} {t.get('caption') or ''}".rstrip())
        out.append("header (TABLE lines name a column by its [number]): "
                   + " | ".join(f"[{j}] {h}" for j, h in enumerate(rows[0])))
        out += [f"row {k}: " + " | ".join(r) for k, r in enumerate(rows[1:], 1)]
        factors = {c["header"]: c["factor"] for s in segs for c in s.get("column_factors") or []}
        if factors:
            out.append("(a cell written as " + t["key"] + ":<row>:<column> is multiplied by the power of ten its "
                       "header prints: " + "; ".join(f"{h!r} x {f:g}" for h, f in factors.items()) + ")")
    return "\n".join(out) or "(no tables with cells)"


def schema_card(spec: dict, labels: list[str] = CARD_LABELS) -> str:
    names = [x for x in labels if x in spec["nodes"]]
    d = pgraph.describe(spec, names)
    common = spec["common"]["node"].get("required") or []
    out = [f"Every record: {', '.join(common)} (required)."] if common else []
    for name, lab in d["labels"].items():
        desc = (lab.get("description") or "").split(". ")[0]
        req = f" (required: {', '.join(lab['required'])})" if lab.get("required") else ""
        props = "; ".join(f"{k}: {str(v).split(' — ')[0]}" for k, v in (lab.get("properties") or {}).items())
        out.append(f"{name}{req}: {desc}.\n  {props}")
    keep = set(names)
    links = [f"{k}: {sorted(set(e.get('from') or []) & keep)} -> {sorted(set(e.get('to') or []) & keep)}"
             for k, e in sorted(spec["edges"].items())
             if set(e.get("from") or []) & keep and set(e.get("to") or []) & keep]
    return "\n".join(out + ["", "Links (type: from -> to, among these labels):"] + links)


def kinds_card(spec: dict) -> str:
    """The quantity kinds the kernel declares: a quantitative Variable names one (quantity_kind)."""
    from . import quantities
    c = quantities.contracts(spec)
    if not c:
        return ""
    return ("\n\nA quantitative Variable names its quantity_kind, one of: " + ", ".join(sorted(c.kinds))
            + ". A result value names its Variable (variable=var/...); a faradaic efficiency, selectivity, yield, rate "
            "or partial current of a product names the product species (target=species/...).")


def missing_required(b: Builder, text: str, only: set | None = None) -> list[str]:
    """Each record written by ``text`` (of ``only``, when given) without a property its label requires, named by its
    record line."""
    common = b.spec["common"]["node"].get("required") or []
    first: dict[str, int] = {}
    for ln, line in enumerate(text.splitlines(), 1):
        tok = line.split()
        if len(tok) >= 2 and "/" in tok[0] and re.fullmatch(r"[A-Z]\w*", tok[1]):
            for rid, _ in expand(tok[0]):
                first.setdefault(b.rid(rid), ln)
    out = []
    for rid, n in b.nodes.items():
        if only is not None and rid not in only:
            continue
        need = list(common) + list(b.spec["nodes"].get(n["label"], {}).get("required") or [])
        lack = [k for k in dict.fromkeys(need) if k not in n["props"]]
        if "name" in lack:                              # a name says which record it is: its id's words
            n["props"]["name"] = rid.rsplit("/", 1)[-1].replace("-", " ").replace("_", " ")
            lack.remove("name")
        if lack:
            out.append(f"line {first.get(rid, 0)}: {rid.rsplit('/', 2)[-2]}/{rid.rsplit('/', 1)[-1]} has no "
                       f"{', '.join(lack)} (required for a {n['label']})")
    return out


def values_of(b: Builder):
    """Every value object the builder holds: (record id, property path, value)."""
    def walk(x, path):
        if isinstance(x, dict):
            if "status" in x and ("value" in x or "lower" in x or "missing_reason" in x or "text" in x):
                yield path, x
                return
            for k, y in x.items():
                if k != "evidence":
                    yield from walk(y, f"{path}.{k}" if path else k)
        elif isinstance(x, list):
            for i, y in enumerate(x):
                yield from walk(y, f"{path}[{i}]")
    for rid, n in b.nodes.items():
        for path, v in walk(n["props"], ""):
            yield rid, path, v


def values_with_sentences(b: Builder):
    """Each value with the sentence ids its evidence cites: (record id, path, value, [sentence id, ...])."""
    for rid, path, v in values_of(b):
        ev = {e.get("id"): e for e in b.nodes[rid]["props"].get("evidence") or [] if isinstance(e, dict)}
        sids = []
        for i in v.get("evidence_ids") or []:
            s = (ev.get(i) or {}).get("sentence")
            if isinstance(s, list):                    # consecutive sentences of one page
                sids += [x for x in s if isinstance(x, str)]
            elif s:
                sids.append(s)
        if sids:
            yield rid, path, v, sids


def _near(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-9 * max(1.0, abs(a), abs(b))


def figurerows_ok(folder: Path) -> bool:
    """Figures are read when the PDF reader (the pdf extra) is installed; a folder made from a fact record has their
    points already, and needs no reader."""
    figs = (docmap.load(folder) or {}).get("figures") or []
    return docmap.available() or bool(figs) and all(f.get("given") for f in figs)


def rules(repo: Path) -> str:
    f = repo / "skills" / "curate-corpus" / "references" / "lines.md"
    if f.is_file():
        return f.read_text(encoding="utf-8")
    from . import lines
    return lines.__doc__ or ""


def fences(text: str) -> str:
    """The lines of an answer: a fenced block's content when there is one, else the answer."""
    m = re.findall(r"```[^\n]*\n(.*?)```", text, re.S)
    body = "\n".join(m) if m else text
    return "\n".join(x for x in body.splitlines() if not x.strip().startswith("```")).strip()


LINE_START = re.compile(r"^(#|USE\b|DEFAULT\b|SERIES\b|L\s|[.<>]|\S+/\S+\s+[A-Z])")


CASCADE = re.compile(r"was not written above|no such record above|write it with N first")


def roots(problems: list[str]) -> list[str]:
    """The problems a fix is asked about: a line that fails only because a record line above it failed is fixed by
    fixing that record line, so it is left out of the list when the section has a problem of its own."""
    own = [p for p in problems if not CASCADE.search(p)]
    return own or problems


ROW = re.compile(r"^\s*`?\s*(S?\d+\.\d+|tab\w*?\d+:\d+:\d+)\s*\|\s*([\w.-]+/[\w.{},-]+)\s*\|\s*([A-Za-z_]\w*)\s*\|"
                 r"\s*([^|]*?)\s*\|\s*([^|]+?)\s*\|\s*([^|]*?)\s*\|\s*([^|`]*?)\s*`?\s*$")
FALLBACK = ("result_values", "conditions", "properties", "settings")


def rows_to_lines(b: Builder, answer: str) -> str:
    """Completeness rows ``<sentence> | <record> | <property> | <key> | <number or low..high> | <unit> | <species/var or
    ->`` as lines: the code puts each number where the record's label keeps it (a list of values gets an entry with the
    key as its id, a map the key, a value property the value), and a property the label does not have goes to the
    first of result_values, conditions, properties, settings the label has. A row naming no built record is left out
    (as a comment)."""
    out: list[str] = []
    made_vars: set[str] = set()
    ix = b.tools.index()

    def known_sid(x: str) -> str:
        """A sentence id as written, or its supplementary twin when the S was left off (1.153 for S1.153)."""
        if ":" in x:
            return x
        try:
            ix.span(x)
            return x
        except (ValueError, KeyError):
            try:
                ix.span("S" + x)
                return "S" + x
            except (ValueError, KeyError):
                return x

    for raw in answer.splitlines():
        m = ROW.match(raw)
        if not m:
            continue
        sid, rid, prop, key, num, unit, about = (x.strip() for x in m.groups())
        sid = known_sid(sid)
        node = b.nodes.get(b.rid(rid)) or next((n for r, n in b.nodes.items() if r.lower() == b.rid(rid).lower()), None)
        if node is None:
            out.append(f"# no record {rid}: {raw.strip()}")
            continue
        declared = b._declared(label=node["label"])
        key = re.sub(r"[^a-z0-9]+", "_", (key if key not in ("", "-") else prop).lower()).strip("_") or prop
        if prop not in declared:
            alt = next((p for p in FALLBACK if p in declared), None)
            if alt is None:
                out.append(f"# {rid} has no {prop}: {raw.strip()}")
                continue
            key = key if key not in ("", "-") and key != alt else prop
            prop = alt
        d = declared[prop]
        kind, item = d.get("type"), (d.get("items") or {}).get("type")
        unit = " 1" if unit in ("-", "", "none") else " " + unit       # 1: a number without a unit
        value = f"{num}{unit} @{sid}"
        fields = []
        if about.startswith("species/"):
            fields.append(f"target={about}")
        var = about if about.startswith("var/") else None
        if kind == "list" and item == "value":
            if prop == "result_values" and var is None:
                var = f"var/{key.replace('_', '-')}"[:44]
                if var not in made_vars and b.rid(var) not in b.nodes:
                    out.append(f'{var} Variable @{sid} | name="{key.replace("_", " ")}"; scale=quantitative')
                    made_vars.add(var)
            if var:
                fields.append(f"variable={var}")
            line = f".{prop}[{key}] = {value}"
        elif kind == "map":
            line = f".{prop}.{key} = {value}"
        elif kind == "value":
            line = f".{prop} = {value}"
        else:
            out.append(f"# {rid}.{prop} holds no number: {raw.strip()}")
            continue
        out += [f"USE {rid}", line + (" | " + "; ".join(fields) if fields else "")]
    return "\n".join(out)


def split_registry(text: str) -> tuple[str, str]:
    """The registry's record lines, and the lines it wrote beyond them (values, links, series), moved to a part of
    their own with ``USE`` naming the record they were written under."""
    keep, extra, cur = [], [], None
    for line in text.splitlines():
        s = line.strip()
        tok = s.split()
        if not s or s.startswith("#") or SECTION.match(s) or (len(tok) >= 2 and "/" in tok[0]
                                                               and re.fullmatch(r"[A-Z]\w*", tok[1])):
            keep.append(line)
            if len(tok) >= 2 and "/" in tok[0] and not s.startswith("#"):
                cur = tok[0]
            continue
        if s.startswith("USE "):
            cur = s.split(None, 1)[1]
            extra.append(line)
            continue
        if cur and (s.startswith(".") or s[0] in "<>") and (not extra or extra[-1] != f"USE {cur}"):
            last_use = next((x for x in reversed(extra) if x.startswith("USE ")), None)
            if last_use != f"USE {cur}":
                extra.append(f"USE {cur}")
        extra.append(line)
    return "\n".join(keep), "\n".join(extra)


def splice(text: str, answer: str, bad: set[int] | None = None) -> str:
    """Apply a fix's replacements (``<n>: <line>``, ``<n>:`` drops it, ``<n>+: <line>`` adds after it) to ``text``. An
    answer with no replacement that reads as whole lines is taken as the section written again. With ``bad`` (the
    numbers of the lines that have problems), only those lines may be replaced or dropped: a line that compiles
    stays as written."""
    lines = text.splitlines()
    rep: dict[int, str | None] = {}
    after: dict[int, list[str]] = {}
    seen = False
    for raw in answer.splitlines():
        m = re.match(r"^\s*(\d+)\s*(\+?)\s*:\s?(.*)$", raw)
        if not m:
            continue
        seen = True
        n, plus, body = int(m.group(1)), m.group(2), m.group(3).rstrip()
        q = re.match(r"^`([^`]*)`", body.strip())        # a line given in backticks, maybe with a remark after it
        if q:
            body = q.group(1)
        if plus:
            after.setdefault(n, []).append(body)
        elif bad is None or n in bad:
            rep[n] = body if body.strip() else None
    if not seen and bad:                                  # problems on named lines: a fix is by line number only
        return text
    if not seen:
        body = [x for x in answer.splitlines() if x.strip()]
        looks = sum(bool(LINE_START.match(x.strip())) for x in body)
        return answer if body and looks >= max(1, len(body) // 2) and len(body) >= len(lines) // 2 else text
    out = []
    for k, line in enumerate(lines, 1):
        if k in rep:
            out.append(rep[k] if rep[k] is not None else "# dropped by the fix: " + line)
        else:
            out.append(line)
        out += after.get(k, [])
    out += after.get(0, [])
    return "\n".join(out)


# ------------------------------------------------------------------------------------------------ the run
class Run:
    def __init__(self, folder: Path, model: Model, repo: Path | None = None, workers: int = 4, fix_rounds: int = 1,
                 checker: Model | None = None, more_parts: int = 3, figure_reader: Model | None = None,
                 figure_reads: int = 2, figure_reader_openai: bool = False, fixer: Model | None = None,
                 more_model: Model | None = None):
        self.folder, self.model, self.workers, self.fix_rounds = Path(folder), model, workers, fix_rounds
        self.checker, self.more_parts = checker, more_parts
        self.fixer = fixer or model                     # fixes: replacement lines for the lines with problems
        self.more_model = more_model or model           # completeness: lines for numbers no value cites
        b = Builder(self.folder, repo)
        self.repo = b.tools.repo
        self.work = self.folder / "work" / "lines"
        self.work.mkdir(parents=True, exist_ok=True)
        self.system = ("You curate one scientific source into a knowledge graph by writing lines in the format "
                       "below. Write only lines, in one fenced block. Cite sentence ids from the source's text; never "
                       "invent a number, and leave out what the source does not state.\n\n" + WHOSE + "\n\n" + rules(self.repo)
                       + "\n\n# Schema\n\n" + schema_card(b.spec) + kinds_card(b.spec))
        self.figures = figurerows.read_figures(self.folder, workers) if figurerows_ok(self.folder) else {}
        self.raster_jobs: list[dict] = []
        if self.figures:                    # panels the drawing cannot give: cropped, read by eye, then merged
            self.raster_jobs = rasterfigure.jobs(self.folder, self.figures)
            if self.raster_jobs and figure_reader is not None:
                rasterfigure.read(self.folder, figure_reader, figure_reads, openai=figure_reader_openai,
                                  workers=workers)
            rasterfigure.merge(self.folder, self.figures)
        self.context = ("# The source, sentence by sentence\n\n" + paper_text(b) + "\n\n# Its tables\n\n"
                        + tables_text(self.folder) + "\n\n# Its figures, read from their drawings\n\n"
                        + figurerows.summary(self.figures))
        self.calls: list[dict] = []

    def ask(self, label: str, task: str, model: Model | None = None, messages: list[dict] | None = None,
            context: str | None = None) -> str:
        """One call: the source's whole context and the task, or ``context`` (an excerpt) in its place."""
        messages = messages or [{"role": "system", "content": self.system},
                                {"role": "user", "content": (self.context if context is None else context)
                                 + "\n\n# Your task\n\n" + task}]
        t = time.time()
        m = model or self.model
        try:
            answer = m(messages)
        except Exception as e:                              # noqa: BLE001 - one failed call costs its section
            usage = getattr(getattr(m, "last", None), "usage", None) or {}      # an answer cut short is paid for too
            self.calls.append({"label": label, "seconds": round(time.time() - t, 1), "error": str(e)[:500], **usage})
            raise CallFailed(f"{label}: {e}") from e
        usage = getattr(getattr(m, "last", None), "usage", None) or {}
        self.calls.append({"label": label, "seconds": round(time.time() - t, 1), **usage})
        (self.work / f"{label}.answer.md").write_text(answer, encoding="utf-8")
        return fences(answer)

    def excerpt(self, sids, before: int = 2, after: int = 1) -> str:
        """The sentences ``sids`` with their neighbours on the page, in page order: the context of a fix or a
        completeness call, which needs these sentences and not the whole source."""
        ix = Builder(self.folder, self.repo).tools.index()
        pos = {}
        for page in ix.order:
            ids = ix.ids(page)
            for k, sid in enumerate(ids):
                pos[sid] = (page, k, ids)
        want: dict[str, None] = {}
        for sid in sids:
            if sid not in pos:
                continue
            page, k, ids = pos[sid]
            for x in ids[max(0, k - before):k + after + 1]:
                want[x] = None
        order = {sid: n for n, sid in enumerate(pos)}
        body = "\n".join(f"{x} {ix.get(x)}" for x in sorted(want, key=order.get))
        return "# Sentences of the source these lines need (with their neighbours)\n\n" + (body or "(none)")

    # ---- stage 2: the registry
    def registry(self) -> tuple[str, dict[str, list[str]]]:
        heads = "\n".join(f"## {k}   ({v})" for k, v in SECTIONS.items())
        text = self.ask("registry", "List every record of this source as a record line (<kind>/<name> <Label> @<sentence> "
                        "| name=\"...\"; and the other properties the schema marks required for its label, such as a "
                        "Claim's statement or a Variable's scale), nothing else: no other properties, values or links "
                        "yet, and no SERIES lines. Put each under the section that will describe it, headed by its name:\n" + heads)
        for k in range(self.fix_rounds):
            b = Builder(self.folder, self.repo)
            problems = compile_lines(b, text, self.figures) + missing_required(b, text)
            if not problems:
                break
            try:
                text = self.fix("registry", text, problems, k + 1)
            except CallFailed:
                break                                   # the lines with problems are dropped at the write
        return text, self.owners(text)

    @staticmethod
    def owners(registry: str) -> dict[str, list[str]]:
        own: dict[str, list[str]] = {k: [] for k in SECTIONS}
        sec = None
        for line in registry.splitlines():
            m = SECTION.match(line.strip())
            if m:
                sec = m.group(1) if m.group(1) in SECTIONS else None
            elif sec and line.strip() and not line.strip().startswith("#"):
                own[sec].append(split_top(line.strip(), "|")[0].split("@")[0].split()[0])
        return own

    # ---- stage 3: the sections
    def section(self, name: str, registry: str, own: list[str]) -> str:
        return self.ask(name, f"Section **{name}**: {SECTIONS[name]}.\n\nThe registry (written above these lines, so "
                        "refer to its records by id; a record line of yours repeats its id and label and adds "
                        "properties):\n```\n" + registry + "\n```\nYour records: " + (", ".join(own) or "none listed")
                        + ". Write their properties, values and links, and any record of this section the registry "
                        "missed. Do not write again a property the registry gave (a record line of yours that repeats "
                        "a registry record gives only new properties), nor one another section writes.")

    # ---- stage 4: fixes
    def fix(self, name: str, text: str, problems: list[str], round_: int) -> str:
        """The lines with problems go back with the lines around them; the answer replaces only those lines
        (``<n>: <line>``, ``<n>:`` to drop it, ``<n>+: <line>`` to add a line after it)."""
        lines = text.splitlines()
        bad = sorted({int(m.group(1)) for p in problems for m in [re.match(r"line (\d+):", p)] if m})
        show = sorted({k for n in bad for k in range(max(1, n - 3), min(len(lines), n + 1) + 1)})
        if not bad:                                      # problems that name no line: show it all
            show = list(range(1, len(lines) + 1))
        numbered, last = [], 0
        for k in show:
            if k > last + 1:
                numbered.append("   ...")
            numbered.append(f"{k:>4}  {lines[k - 1]}")
            last = k
        model = self.fixer
        cited = re.findall(r"\bS?\d+\.\d+\b", "\n".join(lines[k - 1] for k in show) + "\n" + "\n".join(problems))
        tables = "\n\n# Its tables\n\n" + tables_text(self.folder) if re.search(r"\btab\w*\d+:", "\n".join(
            lines[k - 1] for k in show)) else ""
        answer = self.ask(context=self.excerpt(cited) + tables, label=f"{name}.fix{round_}", task=f"Lines of section **{name}** (numbered; lines not shown are fine):\n"
                          "```\n" + "\n".join(numbered) + "\n```\nProblems, each naming its line:\n"
                          + "\n".join(f"- {p}" for p in problems)
                          + "\n\nAnswer ONLY with replacements, one per line: `<n>: <the corrected line>` replaces line "
                            "n, `<n>:` with nothing after it drops line n, `<n>+: <line>` adds a line after line n. A "
                            "record or a USE line that later lines depend on stays (fix it, do not drop it), and a line that only uses a "
                            "record whose line had a problem is fine once that line is fixed. A property "
                            "'written twice with two values' was given already: drop the repeat. Where a value is not "
                            "in the source, drop the line rather than guess. Never repeat a line that has no problem.",
                          model=model)
        return splice(text, answer, set(bad) or None)

    def compile_all(self, registry: str, texts: dict[str, str]) -> tuple[Builder, dict[str, list[str]]]:
        b = Builder(self.folder, self.repo)
        out = {"registry": compile_lines(b, registry, self.figures)}
        missing_required(b, registry)                     # names its records lack: their ids' words
        self.made: dict[int, str] = {id(v): "registry" for _, _, v in values_of(b)}
        for name, text in texts.items():                 # each section starts with no current record
            before = set(b.nodes)
            out[name] = compile_lines(b, text, self.figures)
            out[name] += missing_required(b, text, set(b.nodes) - before)   # records this section made
            for _, _, v in values_of(b):                  # the values this section wrote
                self.made.setdefault(id(v), name)
        return b, out

    def _tried(self, fn, *args):
        try:
            return fn(*args)
        except CallFailed as e:
            return e

    def settle(self, registry: str, texts: dict[str, str], only=None) -> dict[str, list[str]]:
        """Fix rounds: compile, and send each section with problems (of ``only``, when given) back; ``texts`` is
        updated in place. Returns the last problems."""
        for k in range(self.fix_rounds + 1):
            _, problems = self.compile_all(registry, texts)
            bad = [s for s in texts if problems[s] and (only is None or s in only)]
            if not bad or k == self.fix_rounds:
                return problems
            with ThreadPoolExecutor(self.workers) as pool:
                fixed = pool.map(lambda s: self._tried(self.fix, s, texts[s], roots(problems[s]), k + 1), bad)
            texts.update((s, t) for s, t in zip(bad, fixed) if not isinstance(t, CallFailed))
        return problems

    def prune(self, registry: str, texts: dict[str, str]) -> tuple[str, dict[str, str], dict[str, list[str]]]:
        """Drop each line that still has a problem (as a comment, so the numbering stays), and the lines that fail
        because of it, until everything compiles: one bad line costs that line, never its section or the source."""
        dropped: dict[str, list[str]] = {}
        texts = dict(texts)
        for _ in range(8):
            _, problems = self.compile_all(registry, texts)
            problems = {k: [p for p in v if "(required for a" not in p] for k, v in problems.items()}
            if not any(problems.values()):
                break               # a record without a required property is kept: the check names it
            for name, probs in problems.items():
                if not probs:
                    continue
                src = registry if name == "registry" else texts[name]
                lines = src.splitlines()
                nums = {int(m.group(1)) for p in probs for m in [re.match(r"line (\d+):", p)] if m}
                nums = {n for n in nums if 1 <= n <= len(lines)}
                for n in sorted(nums):
                    if not lines[n - 1].lstrip().startswith("#"):
                        dropped.setdefault(name, []).append(lines[n - 1][:160])
                        lines[n - 1] = "# dropped: " + lines[n - 1]
                new = "\n".join(lines)
                if name == "registry":
                    registry = new
                else:
                    texts[name] = new
        return registry, texts, dropped

    # ---- stage 5: completeness
    def uncited(self, b: Builder) -> list[str]:
        """Each sentence with a number that no value cites from it: ``<sid> <sentence> || not cited: <numbers>``. A
        sentence whose uncited numbers are all distinctive (a decimal, or 100 and up) and cited from another sentence
        is taken for a repeat."""
        ix = b.tools.index()
        cited: dict[str, set] = {}
        everywhere: set = set()
        for _, _, v, sids in values_with_sentences(b):
            nums = {float(x) for x in (v.get("value"), v.get("lower"), v.get("upper")) if isinstance(x, (int, float))}
            everywhere |= nums
            for sid in sids:
                cited.setdefault(sid, set()).update(nums)
        out = []
        for page in ix.order:
            if numeric_share(" ".join(ix.get(sid) for sid in ix.ids(page))) >= 0.6:
                continue                                     # a data sheet: its numbers name no record
            for sid in ix.ids(page)[:PAGE_CAP]:              # the sentences the curator was shown
                text = ix.get(sid)
                if sum(c.isalpha() for c in text) < 0.3 * max(1, len(text.replace(" ", ""))):
                    continue                                 # a row of a data sheet, not a sentence
                left = []
                for _, _, vals in numbers(text):
                    if not any(_near(x, y) for x in vals for y in cited.get(sid, ())):
                        left.append(sorted(vals, key=abs)[0])
                left = list(dict.fromkeys(left))
                if left and not all(any(_near(x, y) for y in everywhere) and (x != int(x) or abs(x) >= 100)
                                    for x in left):
                    out.append(f"{sid} {text} || not cited: " + ", ".join(f"{x:g}" for x in left))
        return out

    def more(self, registry: str, texts: dict[str, str], b: Builder) -> dict[str, str]:
        lines = self.uncited(b)
        if not lines or self.more_parts < 1:
            return {}
        k = max(1, -(-len(lines) // self.more_parts))
        groups = [lines[i:i + k] for i in range(0, len(lines), k)]
        built = "\n".join(f"{rid.rsplit('/', 2)[-2]}/{rid.rsplit('/', 1)[-1]} {n['label']} | "
                          f"{str(n['props'].get('name', ''))[:60]}" for rid, n in b.nodes.items())

        def one(gi):
            sids = [x.split(" ", 1)[0] for x in groups[gi]]
            return self.ask(f"more{gi + 1}", model=self.more_model, context=self.excerpt(sids), task="The records built so far (id Label | name):\n```\n" + built + "\n```\n"
                            "These sentences print numbers that no recorded value cites yet:\n" + "\n".join(groups[gi])
                            + "\n\nCompleteness: for each listed number that is a fact of THIS work (a condition, an "
                            "amount, a purity, a composition, an instrument or measurement setting, a count, a result, "
                            "a computed quantity), write ONE row, nothing else:\n"
                            "<sentence> | <built record> | <property> | <key> | <number, low..high, or n ± u> | <unit, or -> | "
                            "<species/... or var/... it is about, or ->\n"
                            "e.g. `7.4 | test/fc-cu-300 | faradaic_efficiency | fe_c2h4 | 43 | % | species/c2h4`\n"
                            "     `2.3 | prep/anneal | conditions | temperature | 450 | °C | -`\n"
                            "     `11.2 | species/cucl2 | properties | purity | 99.9 | % | -`\n"
                            "A result goes on the test, characterization or computation that produced it, never on a "
                            "sample. Keep the sign the sentence prints; a value printed with ± is the value, never the ± alone. A "
                            "bound (<1 %, above 60 %) or a threshold named in discussion is not a measured value: "
                            "skip it. Skip values of cited work (unless this source is a review: then a value it reports for a "
                            "cited study is that study's, on its record), dates, reference "
                            "and equation numbers, figure axis text, numbers inside names, and sentences with no "
                            "such fact.")
        with ThreadPoolExecutor(self.workers) as pool:
            got = list(pool.map(lambda gi: self._tried(one, gi), range(len(groups))))
        return {f"more{gi + 1}": rows_to_lines(b, t) for gi, t in enumerate(got) if not isinstance(t, CallFailed)}

    # ---- stage 6: the checker
    def check_values(self, b: Builder) -> dict[str, list[str]]:
        """The checker reads each value against the sentences it cites; returns {section: [problems]}."""
        ix = b.tools.index()
        items = []
        for rid, path, v, sids in values_with_sentences(b):
            if v.get("value") is None and v.get("lower") is None:
                continue
            quote = " / ".join(ix.span(s)[1] for s in sids)
            shown = v.get("value") if v.get("value") is not None else f"{v.get('lower')}..{v.get('upper')}"
            items.append((self.made.get(id(v), "registry"), rid, path,
                          f"[{rid.rsplit('/', 2)[-2]}/{rid.rsplit('/', 1)[-1]} | {b.nodes[rid]['props'].get('name', '')}]"
                          f" {path} = {shown} {v.get('unit', '')} <- \"{quote[:400]}\""))
        chunks = [items[i:i + 60] for i in range(0, len(items), 60)]
        system = ("You check curated values against the source's sentences. For each numbered line: does the sentence "
                  "state this number, in this unit, for this record and property (the right sample, condition, "
                  "product, quantity)? Report ONLY the wrong lines, one per line: `<n>: WRONG <short reason>`. "
                  "Equivalent notation is fine. If none is wrong, answer `none`.")

        def one(ci):
            text = "\n".join(f"{i}. {it[3]}" for i, it in enumerate(chunks[ci]))
            ans = self.ask(f"check{ci + 1}", "", model=self.checker,
                           messages=[{"role": "system", "content": system}, {"role": "user", "content": text}])
            bad = []
            for ln in ans.splitlines():
                m = re.match(r"^\s*(\d+)\s*[:.)-]\s*WRONG\b\s*(.*)", ln)
                if m and int(m.group(1)) < len(chunks[ci]):
                    bad.append((chunks[ci][int(m.group(1))], m.group(2).strip()))
            return bad
        with ThreadPoolExecutor(self.workers) as pool:
            got = list(pool.map(lambda ci: self._tried(one, ci), range(len(chunks))))
        out: dict[str, list[str]] = {}
        for res in got:
            for (sec, rid, path, line), why in ([] if isinstance(res, CallFailed) else res):
                out.setdefault(sec, []).append(f"value check: {line.split(' <- ')[0]}: {why or 'wrong'}")
        self.checked = {"values": len(items), "flagged": sum(len(v) for v in out.values()),
                        "failed_calls": sum(isinstance(r, CallFailed) for r in got)}
        return out

    def run(self) -> dict:
        try:
            registry, own = self.registry()
        except CallFailed as e:                          # no registry, nothing to build on
            return self._summary({"failed": {"registry": str(e)}, "left_out": {}, "written": False})
        registry, extra = split_registry(registry)
        (self.work / "registry.lines").write_text(registry, encoding="utf-8")
        with ThreadPoolExecutor(self.workers) as pool:
            got = dict(zip(SECTIONS, pool.map(lambda s: self._tried(self.section, s, registry, own[s]), SECTIONS)))
        if extra.strip():
            got = {"registry_values": extra, **got}
        failed = {s: str(t) for s, t in got.items() if isinstance(t, CallFailed)}
        texts = {s: t for s, t in got.items() if s not in failed}
        problems = self.settle(registry, texts)
        if self.more_parts:                              # numbers no value cites yet
            b, _ = self.compile_all(registry, {s: t for s, t in texts.items() if not problems[s]})
            added = self.more(registry, texts, b)
            texts.update(added)
            problems = self.settle(registry, texts, only=set(added))
        flagged: dict[str, list[str]] = {}
        if self.checker is not None:                     # a second reading of every value against its sentence
            b, _ = self.compile_all(registry, {s: t for s, t in texts.items() if not problems[s]})
            flagged = self.check_values(b)
            redo = [s for s in flagged if s in texts]
            with ThreadPoolExecutor(self.workers) as pool:
                fixed = pool.map(lambda s: self._tried(self.fix, s, texts[s], flagged[s], "c"), redo)
            texts.update((s, t) for s, t in zip(redo, fixed) if not isinstance(t, CallFailed))
            problems = self.settle(registry, texts, only=set(redo))
        registry, texts, dropped = self.prune(registry, texts)
        left_out = {s: dropped[s] for s, t in texts.items() if s in dropped and not any(
            x.strip() and not x.lstrip().startswith("#") for x in t.splitlines())}
        for s, t in texts.items():
            (self.work / f"{s}.lines").write_text(t, encoding="utf-8")
        (self.work / "registry.lines").write_text(registry, encoding="utf-8")
        b, final = self.compile_all(registry, texts)
        nodes, links = b.records()
        summary: dict = {"failed": failed, "left_out": left_out, "dropped_lines": dropped,
                         "registry_problems": final["registry"],
                         "records": len(nodes), "links": len(links), "written": False,
                         "raster_panels": {"jobs": len(self.raster_jobs),
                                           "read": sum(1 for r in self.figures.values() for p in r["panels"]
                                                       if p.get("read", {}).get("raster")),
                                           "unconfirmed": {f"{k}{p['panel']}": p["read"]["unconfirmed"]
                                                           for k, r in self.figures.items() for p in r["panels"]
                                                           if p.get("read", {}).get("unconfirmed")},
                                           "unused_lines": {k: r["unused_lines"] for k, r in self.figures.items()
                                                            if r.get("unused_lines")}},
                         "figures_not_read": {k: r.get("not_read") or [f"{k}{p['panel']}: {p['refused'][:120]}"
                                                                      for p in r["panels"] if "refused" in p]
                                              for k, r in self.figures.items()
                                              if r.get("not_read") or any("refused" in p for p in r["panels"])},
                         "value_check": {**getattr(self, "checked", {}), "items": flagged} if self.checker else None}
        if not b.problems and nodes:
            b.write()
            summary["written"] = True
            chk = curate.check(self.folder, self.repo, derive_links=True)
            summary["check_errors"] = chk.get("errors") or []
        return self._summary(summary)

    def tokens(self) -> dict:
        out: dict = {}
        for c in self.calls:
            m = out.setdefault(c.get("model") or "?", {"calls": 0, "prompt": 0, "cached": 0, "completion": 0})
            m["calls"] += 1
            for k in ("prompt", "cached", "completion"):
                m[k] += c.get(k) or 0
        return out

    def _summary(self, summary: dict) -> dict:
        summary["tokens"] = self.tokens()
        summary["calls"] = self.calls
        (self.work / "summary.json").write_text(json.dumps(summary, indent=1, default=str), encoding="utf-8")
        return summary


def curate_folder(folder: Path, model: Model, repo: Path | None = None, workers: int = 4, fix_rounds: int = 1,
                  checker: Model | None = None, more_parts: int = 3, figure_reader: Model | None = None,
                  figure_reads: int = 2, figure_reader_openai: bool = False, fixer: Model | None = None,
                  more_model: Model | None = None) -> dict:
    """Curate one folder (see the module docstring); returns the summary also written to work/lines/summary.json.
    ``checker``: the model of the second reading (None: no value check); ``more_parts``: the completeness calls (0:
    none); ``figure_reader``: a vision-capable model that reads the raster panels ``figure_reads`` times each (None:
    only readings already in work/figures/raster/ are used)."""
    return Run(folder, model, repo, workers, fix_rounds, checker, more_parts, figure_reader, figure_reads,
               figure_reader_openai, fixer, more_model).run()


# ------------------------------------------------------------------------------------------------ models
class CutAnswer(RuntimeError):
    """An answer that stopped at the token limit; ``partial`` holds what came before."""

    def __init__(self, message: str, partial: str):
        super().__init__(message)
        self.partial = partial


def chat_client(base_url: str, model: str, key: str | None, max_tokens: int = 32000, timeout: int = 600,
                tries: int = 3, extra: dict | None = None, whole: bool = False) -> Model:
    """An OpenAI-compatible chat endpoint (``<base_url>/chat/completions``), streamed so that a long answer is not cut
    by a proxy's limit on buffered answers; a 5xx or a dropped stream is tried again. ``extra``: fields the endpoint
    takes beside the standard ones (``{"chat_template_kwargs": {"reasoning_effort": "low"}}``). An answer with no text
    (a model that spent ``max_tokens`` reasoning) is an error, never an empty answer; with ``whole``, so is one cut at ``max_tokens`` (:class:`CutAnswer`). The
    key is never logged."""
    key = key.strip() if key else key                    # a newline read from a file would put the key into an error's text
    url = base_url.rstrip("/") + "/chat/completions"
    # OpenAI's own reasoning models refuse ``max_tokens``; other services may know no other name
    host = urllib.parse.urlparse(url).hostname or ""
    limit = "max_completion_tokens" if host.endswith("api.openai.com") else "max_tokens"

    def once(messages: list[dict]) -> str:
        body = json.dumps({"model": model, "messages": messages, limit: max_tokens, "stream": True,
                           "stream_options": {"include_usage": True}, **(extra or {})}).encode()
        req = urllib.request.Request(url, body, {"Content-Type": "application/json", "Accept": "text/event-stream",
                                                 **({"Authorization": f"Bearer {key}"} if key else {})})
        parts, done, finish = [], False, None
        with urllib.request.urlopen(req, timeout=timeout) as r:
            for raw in r:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    done = True
                    break
                chunk = json.loads(data)
                if chunk.get("usage"):
                    u = chunk["usage"]
                    call.last.usage = {"model": model, "prompt": u.get("prompt_tokens"),
                                       "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens"),
                                       "completion": u.get("completion_tokens")}
                for choice in chunk.get("choices") or []:
                    parts.append((choice.get("delta") or {}).get("content") or "")
                    finish = choice.get("finish_reason") or finish
                    done = done or finish is not None
        if not done:
            raise ConnectionError("the stream ended before the answer did")
        text = "".join(parts)
        if not text.strip():
            raise RuntimeError(f"{model} gave no text (finish_reason {finish}): at max_tokens={max_tokens} it may "
                               "have spent the answer reasoning; lower its reasoning effort")
        if whole and finish in ("length", "content_filter"):
            raise CutAnswer(f"{model} gave no whole answer (finish_reason {finish})", text)
        return text

    def call(messages: list[dict]) -> str:
        call.last.usage = None
        k = busy = 0
        while True:
            try:
                return once(messages)
            except urllib.error.HTTPError as e:
                if e.code == 429 and busy < 8:            # too many calls in flight: wait for a slot
                    busy += 1
                    time.sleep(15 * busy + random.uniform(0, 10))
                    continue
                if e.code < 500 or k == tries - 1:
                    raise RuntimeError(f"{url}: HTTP {e.code}: {e.read()[:300]!r}") from None
            except (ConnectionError, TimeoutError, urllib.error.URLError):
                if k == tries - 1:
                    raise
            k += 1
            time.sleep(10 * k)
    call.last, call.model = threading.local(), model    # the token use of this thread's last call
    return call


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m scale.curate_lines", description=__doc__.split("\n\n")[0])
    ap.add_argument("folder", type=Path)
    ap.add_argument("--model", required=True, help="a Claude model id, or the endpoint's model id with --base-url")
    ap.add_argument("--base-url", help="an OpenAI-compatible endpoint (…/v1) instead of the Messages API")
    ap.add_argument("--key-env", help="the environment variable holding the endpoint's key")
    ap.add_argument("--extra", default="{}", help="JSON fields for the endpoint, such as "
                    "'{\"chat_template_kwargs\": {\"reasoning_effort\": \"low\"}}'")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--fix-rounds", type=int, default=1)
    ap.add_argument("--checker-model", help="the model that reads every value against its sentence (same endpoint); "
                    "none: no value check")
    ap.add_argument("--checker-extra", default="{}", help="JSON fields for the checker's requests")
    ap.add_argument("--more-parts", type=int, default=3, help="completeness calls (0: none)")
    ap.add_argument("--fix-model", help="the model that writes the fixes ('checker': the checker model; default: "
                    "--model)")
    ap.add_argument("--more-model", help="the model that writes the completeness lines ('checker': the checker "
                    "model; default: --model)")
    ap.add_argument("--figure-reader-model", help="a vision-capable model that reads raster figure panels (same "
                    "endpoint); none: only readings already written in work/figures/raster/ are used")
    ap.add_argument("--figure-reader-extra", default="{}", help="JSON fields for the figure reader's requests")
    ap.add_argument("--figure-reads", type=int, default=2, help="independent readings of each raster panel")
    a = ap.parse_args(argv)

    def client(name, extra):
        if a.base_url:
            return chat_client(a.base_url, name, os.environ.get(a.key_env) if a.key_env else None,
                               extra=json.loads(extra))
        from .ask import messages_client
        return messages_client(name)
    model = client(a.model, a.extra)
    checker = client(a.checker_model, a.checker_extra) if a.checker_model else None
    reader = client(a.figure_reader_model, a.figure_reader_extra) if a.figure_reader_model else None
    def pick(name):
        return None if not name else checker if name == "checker" else client(name, a.extra)
    s = curate_folder(a.folder, model, workers=a.workers, fix_rounds=a.fix_rounds, checker=checker,
                      more_parts=a.more_parts, figure_reader=reader, figure_reads=a.figure_reads,
                      figure_reader_openai=bool(a.base_url), fixer=pick(a.fix_model), more_model=pick(a.more_model))
    print(json.dumps({k: v for k, v in s.items() if k != "calls"}, indent=1, default=str))
    return 0 if s["written"] and not s.get("check_errors") and not s["failed"] else 1


if __name__ == "__main__":
    sys.exit(main())
