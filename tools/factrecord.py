"""A fact record of one source: everything it states, as short facts in our own words, independent of the schema.

    python -m scale.factrecord run <folder> --model <id> [--checker-model <id>] [--base-url <.../v1> --key-env VAR]
    python -m scale.factrecord folder <folder> --out <new>     # a curation folder made from the record, without the paper
    python -m scale.factrecord text <folder> [--out FILE]      # the record as page texts

A graph holds what the schema of its day has a place for. A fact record is made before any schema is seen, so that a
later schema can be served from it without the source. The folder is a curation folder (``scale source start``, then
``scale source map``). Code decides what has to be accounted for; the model writes facts; code checks them:

1. **Inventory, in code** (:func:`inventory`). Every sentence of the page texts and every number printed in it, every
   table cell and every plotted series read (:mod:`scale.figurerows`, :mod:`scale.rasterfigure`). Reference lists,
   and numbers that only label something (Fig. 3, [12]), are set aside by rule and counted.
2. **Names (one call).** The samples, methods and symbols, so that every part calls a thing by one name.
3. **Facts (one call per part of the text, in parallel).** One line per fact (:data:`FORMAT`); a sentence that states
   nothing is listed with a reason. No schema is shown.
4. **Tables and figures (one call).** The model names what a column or a series is; code writes the cells and points.
5. **Gaps (at most ``gap_parts`` calls).** The sentences and numbers nothing accounts for go back once, with the lines
   that failed a check (a number its sentence does not print, a run of words copied from the source).
6. **Claims, with ``--second-claims`` (two calls).** The checker model lists the source's claims on its own; those the
   record lacks are added. Off by default: the check below finds missing claims too.
7. **Thin sentences (at most ``gap_parts`` calls).** Code finds the sentences many of whose words are in no fact near them
   (:func:`thin`): a detail left out of a sentence that has facts, which a model reading along seldom notices. They go
   back with their facts, for what is missing.
8. **Check (one call per part, another model, and one or two to answer it).** Each fact against its sentences: a wrong
   one is corrected or dropped, and says so; a wrong citation is put right; what no fact says is added.

The record is ``work/facts/record.json``. What is still unaccounted for is in its ``not_captured``, never hidden: a
record is not claimed to be complete. ``work/facts`` is what to keep; the models' raw answers are in
``work/fact_answers`` and can repeat the source's words. It holds no sentence of the source, but it can hold every value of a table: keep
a record of a source in copyright as private as the source until its rights holder or library says otherwise.
"""
from __future__ import annotations

import argparse
import functools
import hashlib
import json
import os
import re
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Callable

from . import docmap, figurerows, figurestore, rasterfigure, sourcetext
from .sentences import SentenceIndex, numbers

Model = Callable[[list[dict]], str]
TYPES = {"R": "result", "C": "condition", "M": "material", "P": "procedure", "O": "observation", "K": "claim",
         "L": "limitation", "D": "definition"}
STRENGTH = ("shown", "suggested", "speculated")
COPIED = 8                           # this many words in a row of a source sentence is a copied phrase
PART = 80                            # sentences of one facts call
FORMAT = """One line per fact, seven fields separated by ` | `:

<sentences> | <type> | <subject> | <property or statement> | <value> | <unit> | <context>

- sentences: the ids it rests on (`3.4` or `3.4,3.5`), only ids shown.
- type: R result (measured or computed), C condition or setting, M material, composition, amount or supplier,
  P procedure step, O qualitative observation, K claim or interpretation, L limitation, uncertainty or negative
  result, D definition, equation or assumption. Add `*` when it is another work's, cited here (`R*`, `K*`).
- subject: what the sentence says it of. A sample, material, method or system on the names list goes by its name there;
  anything else by the sentence's own word. A group stays the group (`amines`, not the one amine on the list), and a
  sentence that goes on about the sample of the one before keeps that sample. Never the nearest name on the list.
- property or statement: a property (`CO faradaic efficiency`), or for P, O, K, L, D a full statement in your own words.
- value: the number as printed (`12.5`, `-0.8`, `10..50`, `~85`, `>12`, `3.2 ± 0.1`), a word value, or `-`.
- unit: as printed with its reference or basis (`V vs RHE`, `mA cm-2`), or `-`.
- context: everything needed to read the fact alone: conditions, comparison, method, target product; for K and L start
  with `shown`, `suggested` or `speculated`, then where it applies and what supports it; for a cited fact the
  reference (`ref 12`).

A sentence that states nothing to keep goes on a line `- <sentences> | <reason>`: navigation, boilerplate, repeat of
<sentence>, or garbled. Background and cited knowledge ARE kept (with `*`).
Example:
4.2 | R | Cu-300 | CO faradaic efficiency | 43 | % | at -0.9 V vs RHE, 0.1 M KHCO3, H-cell; target CO
4.2,4.3 | K | Cu-300 | Grain boundaries, not surface area, set the activity | - | - | suggested; from the area-normalized rates
- 4.5 | navigation"""
RULES = ("Record EVERYTHING the sentences state: every number, setting, material, supplier, instrument, method, result, "
         "trend, comparison, interpretation, limitation and cited finding. One value per line; a list of values is one "
         "line each. Never copy a run of 8 or more words of the source; write statements shortly, in your own words. "
         "Never add what the source does not say, and never convert a unit.")
CHECK = """You check a record made from a scientific source, for readers who will never see the source. Under each sentence stand
the facts recorded from it: `<number>. <type> | <subject> | <property or statement> | <value> | <unit> | <context>`
(`*` after the type: another work's).
1. Take each sentence clause by clause: every number, name, condition, step, comparison, reason, exception and hedge
in it must be in a fact under it, under a neighbouring sentence, or plainly in another one. For one that is in none,
write `MISSING <sentence id> | <what is missing, in your own words>`. Not missing: headings, navigation, boilerplate,
references, what a fact says in other words.
2. For a fact that is wrong (a number, unit, condition, product or direction the sentence does not give; a subject the
sentence does not speak of; more than the sentence says; another work's result as this one's), write
`<number>: WRONG <what is wrong, at most 12 words>`.
3. For a right fact that belongs to another sentence, `<number>: CITE <sentence id>`.
Those lines only, or `none`. Never comment on what is right."""
LABELLED = re.compile(r"(?:\b(?:figs?|figures?|tables?|tab|schemes?|eqs?|eqn|equations?|refs?|references?|sections?|chapter|"
                      r"notes?|vol|no|pp?|(?P<step>step))\b\.?\s*\(?S?|(?P<list>\[[\d,\s–-]*))$", re.I)
WORDS = {w: float(n) for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}
WORDS.update({"twice": 2.0, "double": 2.0, "doubled": 2.0, "triple": 3.0, "half": 0.5, "single": 1.0, "both": 2.0})
UNIT = r"(?:%|°|(?:wt|mol|at|vol)\.?\s?%|(?:[kmMGµμnp]?(?:V|A|W|J|Pa|mol|g|L|l|m|s|Hz|eV|cal|bar|K|M|C|F|N|Ω|S|T|Torr|atm)|cm|h|hr|hours?|min|sec|ppm|ppb|" \
       r"Å|rpm|sccm|days?|years?|cycles?|electrons?)(?![A-Za-z\d]))"
SPLIT = re.compile(r"(?:(?<=\s)|^)\|(?=\s|$)")         # the bar between two fields, also where a field is left empty
YEAR = re.compile(r"\b(?:19|20)\d\d\b")


class RecordError(RuntimeError):
    """The folder cannot be recorded (no page texts)."""


# ------------------------------------------------------------------------------------------------ inventory, in code
ENTRY = re.compile(r"doi\.org|\bdoi\b|\b\d+\s*[–-]\s*\d+\b|\bet al\b|,\s*\d+\s*[,(]|\(\d+\)", re.I)
AUTHORS = re.compile(r"\b[A-Z]\.(?:[ -]?[A-Z]\.)*\s?[A-Z][\w’'-]+\s*(?:,|;|and\b|&)|\b[A-Z][\w’'-]+,?\s(?:[A-Z]\.[ -]?)+(?:,|;|and\b|&|$)")


TELLS = re.compile(r"\b(?:was|were|is|are|has|have|had|we|showed|reported|found|demonstrated|observed|proposed|can|could)\b")


def _entry(t: str) -> bool:
    """Does the sentence read as (a piece of) a reference: a year with pages, a volume or a DOI, or two authors?
    Prose that names its sources by author and year is not one."""
    if TELLS.search(t) and not AUTHORS.search(t) and "doi" not in t.lower():
        return False
    return bool(YEAR.search(t) and ENTRY.search(t)) or len(AUTHORS.findall(t)) >= 2 or "doi.org/" in t \
        or len(re.findall(r"\b[A-Z][\w’'-]+ [A-Z]{1,3}(?:,|\.)", t)) >= 3


def reference_list(sents: list[tuple[str, str]]) -> set[str]:
    """The sentences of the reference list: after its heading, or, with no heading in the text, from the first long run
    of entries; where most neighbours read as entries (a Methods section printed after it is not part of it)."""
    like = [_entry(t) for _, t in sents]
    marks = [a or bool(YEAR.search(t)) for a, (_, t) in zip(like, sents)]
    at = next((i for i, (_, t) in enumerate(sents)
               if i > len(sents) * 0.3 and (re.search(r"(?:^|\s)(?:References(?: and notes)?|Literature cited|Notes and "
                                                      r"references)\b", t[:60]) or re.search(r"\bREFERENCES\b", t))), None)
    run = next((i for i in range(int(len(sents) * 0.3), len(sents) - 11)
                if like[i] and sum(like[i:i + 12]) >= 8), None)
    start = min((i for i in (at, run) if i is not None), default=len(sents))
    def among(i: int) -> bool:                           # not the first sentence of a section printed after the list
        return like[i] or i == at or any(like[max(start, i - 3):i]) and any(like[i + 1:i + 4]) or i <= start + 2
    return {sents[i][0] for i in range(start, len(sents))
            if among(i) and sum(marks[max(start, i - 3):i + 4]) >= 0.4 * len(marks[max(start, i - 3):i + 4])}


def running_heads(sents: list[tuple[str, str]], pages: int = 3) -> dict[str, set[str]]:
    """{sentence: its numbers that a running head or foot prints}: a number between the same characters on at least
    ``pages`` pages (a journal's volume, DOI and article number)."""
    at: dict[tuple, set] = {}
    where = []
    per: dict[str, list] = {}
    for sid, _ in sents:
        per.setdefault(sid.split(".")[0], []).append(sid)
    edge = {s for ids in per.values() for s in (*ids[:3], *ids[-3:])}      # a head or a foot stands at the page's edge
    for sid, t in sents:
        for a, z, _ in numbers(t):
            key = (t[max(0, a - 10):a], t[a:z], t[z:z + 10])
            if sid in edge and len(key[0]) + len(key[2]) >= 12 and not re.match(rf"\s?{UNIT}", t[z:]) and not re.search(r"(?:pH|[=~≈])\s?$", t[:a]):    # a condition is no head
                at.setdefault(key, set()).add(sid.split(".")[0])
                where.append((sid, key))
    out: dict[str, set] = {}
    for sid, t in sents:                                 # a publisher's digit strip, with the page number before it
        for m in re.finditer(r"(?:(\d+)\s+)?Vol\W{0,3}\((0123456789|1234567890)\)", t):
            out.setdefault(sid, set()).update(filter(None, m.groups()))
    for sid, key in where:
        if len(at[key]) >= pages:
            out.setdefault(sid, set()).add(key[1])
    first: dict[str, tuple] = {}                         # a head with the page's own number: "Catalysts 2022, 12, 740 3 of 15"
    for sid, t in sents:
        first.setdefault(sid.split(".")[0], (sid, t))
    tops = [(sid, t, re.sub(r"\d+", "#", t)) for sid, t in first.values()]
    for sid, t, masked in tops:
        n = max((k for k in range(12, min(90, len(masked)) + 1)
                 if sum(o.startswith(masked[:k]) for _, _, o in tops) >= pages), default=0)
        head = masked[:n]
        if head.count("#") >= 2:                         # as far as the pages agree, and not into the sentence after it
            cut = re.match(r"\s*".join(r"\d+" if x == "#" else re.escape(x) for x in re.findall(r"#|[^#\s]+", head)), t)
            out.setdefault(sid, set()).update(re.findall(r"\d+", cut.group()) if cut else ())
    return out


def printed(text: str) -> list[tuple[str, set[float]]]:
    """The numbers of a sentence that can be facts: (as printed, its values); labels and citations are left out."""
    ticks = axis_ticks(text)

    def labels(a: int, z: int) -> bool:
        m = LABELLED.search(text[max(0, a - 24):a])
        if m and m["step"]:                              # `step 2` is a label, `step 0.02°` a setting
            return "." not in text[a:z] and not re.match(rf"\s?{UNIT}", text[z:])
        return bool(m) and not (m["list"] and re.match(rf"[\d.,\s–-]*\]\s?{UNIT}", text[z:]))      # `[300, 500] K` is a range
    return [(text[a:z], vals) for a, z, vals in numbers(text) if not labels(a, z)
            and not any(p <= a and z <= q for p, q in ticks)]


def axis_ticks(text: str) -> list[tuple[int, int]]:
    """Where a text holds the tick labels of a plot's axis: at least five numbers with nothing between them, evenly spaced."""
    out = []
    for m in re.finditer(r"[-−]?\d+(?:\.\d+)?(?: +[-−]?\d+(?:\.\d+)?){4,}", text):
        at = [(m.start() + q.start(), m.start() + q.end(), float(q.group().replace("−", "-"))) for q in re.finditer(r"[-−]?\d+(?:\.\d+)?", m.group())]
        i = 0
        while i < len(at) - 4:
            step, k = at[i + 1][2] - at[i][2], i + 1
            while step and k + 1 < len(at) and abs(at[k + 1][2] - at[k][2] - step) <= 1e-6 * max(1.0, abs(at[k + 1][2])):
                k += 1
            if k - i >= 4:
                out.append((at[i][0], at[k][1]))
                i = k + 1
            else:
                i += 1
    return out


COMMON = """this that these those with from which were been have also into than then their there therefore however thus while
during both between after before under over such using used more most other each only shown shows show figure figures results
result respectively observed obtained indicating indicates indicate suggesting suggest moreover furthermore addition
additionally according found based reported study work here where when because very well could would should might some many
much same different various several being does table seen given present presented could first second further""".split()
THIN = 0.45                          # this share of a sentence's words in no fact near it: something may be left out


def _stems(text: str) -> dict[str, str]:
    """The words that carry a text's content, by their first letters: {stem: word}."""
    return {w[:6].lower(): w for w in re.findall(r"[A-Za-z0-9]*[A-Za-z][A-Za-z0-9]{3,}|\b[A-Z][A-Za-z0-9]{1,2}\b", text) if w.lower() not in COMMON}


NOTHING = re.compile(r"author|affiliat|correspond|citation|copyright|licen[cs]e|boilerplate|publisher|keyword|reference|heading|header|footer|title|"
                     r"caption|acknowledg|funding|repeat|same as|duplicate|already|garbled|axis|label|journal|page|received|conflict|competing|"
                     r"contribution|availab|supplement|roadmap|outline|points? to|see ", re.I)


def held_back(body: list[tuple[str, str]], aside: dict[str, str]) -> set[str]:
    """The sentences set aside for a reason that does not say they hold nothing ("background", "general knowledge", none):
    what they say is still asked for."""
    text = dict(body)
    return {s for s, why in aside.items() if s in text and not NOTHING.search(why) and len(_stems(text[s])) >= 6}


def thin(body: list[tuple[str, str]], facts: list[dict], but: set[str] = frozenset(), share: float = THIN) -> dict[str, list[str]]:
    """{sentence: its words no fact on it or on a neighbour holds} where they are many."""
    at = {s: k for k, (s, _) in enumerate(body)}
    said: dict[int, set] = {}
    for f in facts:
        own = set(_stems(_said(f)))
        for s in f["sentences"]:
            if s in at:
                for k in range(at[s] - 1, at[s] + 2):
                    said.setdefault(k, set()).update(own)
    out = {}
    for k, (s, text) in enumerate(body):
        own = _stems(text)
        lost = [w for x, w in own.items() if x not in said.get(k, ())]
        if s not in but and len(lost) >= 4 and len(lost) >= share * len(own):
            out[s] = lost
    return out


def _plain(row: list[str]) -> list[str]:
    return [re.sub(r"\W", "", c).lower() for c in row]


def _heads(rows: list[list[str]], old: list[str]) -> bool | None:
    """Is the first row of a continued table a header of its own? True on evidence: words above numbers, and the first
    header's first cell or units in half of the cells. None when it could be one."""
    first = [c.strip() for c in rows[0]]
    cells = [c for c in first[1:] if c]
    if first[0] and _plain(first[:1]) == _plain(old[:1]):
        return True
    if not cells or any(re.match(r"[~<>≥≤±+−–-]*\s*\d|(?:n\.?\s?[da]\.?|trace|[-–—]+)$", c, re.I) for c in cells):
        return False
    if not any(re.match(r"[~<>≥≤−-]?\s*\d", c.strip()) for r in rows[1:] for c in r[1:]):
        return False
    return True if 2 * sum(_label(c)[1] != "-" for c in cells) >= len(cells) else None


def inventory(folder: Path, figures: bool = True) -> dict:
    """{"index", "sentences": [(id, text)], "references": {id}, "tables": {key: {...}}, "figures": readings}. Without
    ``figures`` no figure is opened: each the map lists is said not to be read."""
    texts = sorted((folder / "work" / "texts").glob("*.txt"))
    if not texts:
        raise RecordError(f"{folder}: no page texts (scale source start)")
    ix = SentenceIndex("\n".join(p.read_text(encoding="utf-8") for p in texts))
    sents = [(sid, ix.get(sid)) for p in ix.order for sid in ix.ids(p)]
    tables = {}
    for t in (docmap.load(folder) or {}).get("tables") or []:
        page, key, k = t.get("page") or t.get("caption_page"), t["key"], 1
        tables[key] = {"caption": t.get("caption") or "", "page": page, "header": [], "rows": []}
        if t.get("read") != "by eye" and _run_together(folder, t.get("segments") or []):
            tables[key]["run_together"] = True
        for s in t.get("segments") or []:
            if not (folder / s["tsv"]).is_file():
                continue
            rows = [r.split("\t") for r in (folder / s["tsv"]).read_text(encoding="utf-8").splitlines()]
            have = tables[key]
            if rows and have["header"] and _plain(rows[0]) == _plain(have["header"]):
                rows = rows[1:]                          # the header printed again
            elif rows and have["header"] and (own := _heads(rows, have["header"])) is None:
                have.setdefault("unsure", []).append(len(have["rows"]) + 1)
            elif rows and have["header"] and own:
                k += 1                                   # a part under a header of its own is a table of its own
                key = f"{t['key']}-{k}"
                have = tables[key] = {"caption": t.get("caption") or "", "page": s.get("page") or page, "header": [], "rows": []}
            if rows and not have["header"]:
                have["header"], rows = rows[0], rows[1:]
            have["rows"] += rows
            if t.get("read") == "by eye":
                have["by_eye"], have["doubt"] = True, {tuple(x) for x in t.get("doubt") or []}
    if figures:
        read = figurerows.read_figures(folder) if docmap.available() else {}
        read = rasterfigure.merge(folder, read) if read else read
    else:
        read = {f["key"]: {"not_read": "figures were not read in this run"} for f in (docmap.load(folder) or {}).get("figures") or []}
    return {"index": ix, "sentences": sents, "references": reference_list(sents), "heads": running_heads(sents), "tables": tables, "figures": read,
            "in_tables": in_tables(sents, tables)}


TABLE = """The image is a page of a paper. Transcribe {label} ({caption}) as tab-separated lines: first one header line
(a header of several levels joined into one, with the units), then one line per data row, a cell left empty where the
table leaves it empty, a row group's name repeated in the first cell of its rows. Copy every number exactly as printed.
The lines only."""


def _digits(text: str) -> list[str]:
    """The numbers of a text as runs of digits, however they were set: a page's text layer runs ``10^3`` into 103 and
    ``174 986`` into 174986."""
    return re.findall(r"\d+(?:\.\d+)?", re.sub(r"(?<=\d)[ ,\u2009\u202f](?=\d{3}(?!\d))", "", re.sub(r"[\^{}]", "", text)))


def _run_together(folder: Path, segments: list[dict]) -> bool:
    """Did the document map set several rows of the table in one: two cells of a row with three numbers or more each?"""
    one = r"[~<>≥≤∼−-]?\d[\d.,]*(?:\s*±\s*[\d.]+)?[a-z*]?"
    for s in segments:
        p = folder / s["tsv"]
        for line in p.read_text(encoding="utf-8").splitlines() if p.is_file() else ():
            if sum(bool(re.fullmatch(rf"{one}(?:\s+{one}){{2,}}", c.strip())) for c in line.split("\t")) > 1:
                return True
    return False


def _digits_lost(folder: Path, segments: list[dict], words: list[str]) -> float:
    """The share of the numbers in the map's cells that a new reading of the table does not have."""
    had = Counter(d for s in segments if (folder / s["tsv"]).is_file()
                  for d in _digits((folder / s["tsv"]).read_text(encoding="utf-8").replace("\t", " | ").replace("\n", " | ")))
    return sum((had - Counter(words)).values()) / max(1, sum(had.values()))


def read_tables(folder: Path, look: Model, openai: bool = False) -> None:
    """The tables whose cells the document map could not read or ran together, transcribed from the page image by a vision model and
    written as the map's cells are. One whose numbers the page text mostly does not print is refused (the map's cells, if any, stay); a single cell it does
    not print is kept as doubtful. A call that failed leaves the table unread, for the next run."""
    m = docmap.load(folder) or {}
    texts = "\n".join(p.read_text(encoding="utf-8") for p in sorted((folder / "work" / "texts").glob("*.txt")))
    ix, changed = SentenceIndex(texts), False
    for t in m.get("tables") or []:
        old = t.get("segments")
        if t.get("read") or old and (len(old) > 1 or not _run_together(folder, old)):      # one page is read: not a table of several
            continue
        page, pdf = str(t.get("page") or t.get("caption_page")), figurerows._pdf_path(folder, m, t)
        at = t.get("pdf_page") or (int(page) if page.isdigit() else None)      # an SI page's label is not its number
        if pdf is None or at is None:
            continue
        png = folder / "work" / "tables" / f"{t['key']}.png"
        png.parent.mkdir(parents=True, exist_ok=True)
        png.write_bytes(sourcetext.render_page(pdf, at, 200))
        prompt = TABLE.format(label=t.get("label") or t["key"], caption=(t.get("caption") or "")[:200])
        got = look([{"role": "user", "content": rasterfigure._content(prompt, png, openai)}])
        if not got.strip():
            continue
        rows = [x.split("\t") for x in re.sub(r"```\w*", "", got).splitlines() if x.strip()]
        rows = rows[next((n for n, r in enumerate(rows) if len(r) > 1), len(rows)):]      # a line of one cell heads a group
        there = {abs(v) for s in ix.pages.get(page, []) for _, _, vals in numbers(s) for v in vals}
        cells = [v for row in rows for c in row for v in _values(c)]
        printed = " ".join(ix.pages.get(page, []))
        digits = {*_digits(printed), *re.findall(r"\d+(?:\.\d+)?", printed)}      # joined, and as two cells side by side
        words = [d for row in rows for c in row for d in _digits(c)]
        said = [w for row in rows for c in row for w in re.findall(r"[^\W\d_]{3,}", c.lower())]
        known = set(re.findall(r"[^\W\d_]{3,}", printed.lower()))

        def doubtful(c: str) -> bool:
            return any(d not in digits for d in _digits(c)) and not (_values(c) and all(_has(v, there) for v in _values(c)))
        if len(rows) < 2 or not words and sum(w in known for w in said) < 0.8 * max(1, len(said)) or words and not there or (sum(_has(v, there) for v in cells) < 0.95 * len(cells)
                                          and sum(d in digits for d in words) < 0.95 * len(words)):
            t["read"] = "kept as mapped" if old else "refused"
        elif old and _digits_lost(folder, old, words) > 0.05:         # a reading that stopped short of the map's cells
            t["read"] = "kept as mapped"
        else:
            tsv = f"work/tables/{t['key']}.tsv"
            (folder / tsv).write_text("\n".join("\t".join(c.strip() for c in row) for row in rows) + "\n", encoding="utf-8")
            t["segments"], t["read"] = [{"tsv": tsv, "page": page, "rows": len(rows)}], "by eye"
            t["doubt"] = [[i, j] for i, row in enumerate(rows[1:], 1) for j, c in enumerate(row) if doubtful(c)]
        changed = True
    if changed:
        (folder / "work" / "doc_map.json").write_text(json.dumps(m, indent=1, ensure_ascii=False), encoding="utf-8")


PICTURE = """

After those lines, write what else the image shows that is a fact of the work, for readers who will never see it: one
line each, at most 25, panel by panel:

- a micrograph: its scale bar, the width of the field it gives, the shape, size, surface and arrangement of what is
  seen, and how the panels differ from each other (which is larger, denser, smoother);
- an element map: each element, where it lies, and which are dense and which sparse;
- a spectrum or diffractogram: every peak and shoulder with its position, its printed label and its series, and which
  series is strongest there;
- a contour or colour map: the range of the colour scale, and the position and value of each maximum and minimum;
- a pie, a printed inset or table: every part or cell with its row and column;
- a scheme or a molecule: every labelled part, what it is attached to or connected with and where, and the steps in order;
- a plot: which series is highest and lowest, where they cross, where one levels off or turns;
- every other number written on the image (angles, fitted values, spacings).

Only what is printed or plainly visible, never what it means, and no plotted point again. In your own words, with the bars:

<panel letter or -> | <R, C, M or O> | <subject> | <property or statement> | <value or -> | <unit or -> | <context or ->

The subject is the sample, material or system shown, by the name its legend, label or caption gives it (`Cu-300`, `Cu foil`), or
several of them (`Cu-300, Cu-200`); never a mark, a colour, a line, a peak, a map or `the figure`: those open the statement.

Nothing when there is nothing else."""


LOOK_AGAIN = """This image is a figure of a scientific paper. A reader who will never see it has only the notes below. Look at the
image again, panel by panel, and write what the notes lack or have wrong, one line each, at most 25:

- a scale bar and the width of the whole field it gives; every printed number, angle, spacing, label and legend entry;
- for each series of a plot: where it peaks, dips, levels off, starts and ends, with both coordinates, read against the ticks;
- for each micrograph or map: shape, size and arrangement, and how each panel differs from the others;
- which sample or series is the highest, the lowest, or unlike the rest, and in what;
- a note ([n1], [n2], ...) that the image contradicts, written again in full as it should be, with everything in it that is right,
  after its number: `[n2] b | O | ...`.
  Write what is so, never about the notes ("replaces", "not 5 as stated"): only the last form is kept.

Only what is printed or plainly visible, in your own words, with the bars and nothing else:

<panel letter or -> | <R, C, M or O> | <subject> | <property or statement> | <value or -> | <unit or -> | <context or ->

The subject is the sample, material or system shown, by the name its legend, label or caption gives it (`Cu-300`, `Cu foil`), or
several of them (`Cu-300, Cu-200`); never a mark, a colour, a line, a peak, a map or `the figure`: those open the statement.

`none` when the notes lack nothing.

# The notes

"""


unfenced = rasterfigure.unfenced


def added(first: str, more: str) -> str:
    """A reading with what a second look adds: new series and lines on the picture. A series the first reading has (its
    legend and the same x values) is not taken twice, and nothing of the first reading is changed."""
    def series(text: str) -> list[tuple[str, set]]:
        r = rasterfigure.parse("\n".join(x for x in text.splitlines() if not picture_line(x)))
        got: dict[tuple, tuple[str, set]] = {}
        for p in r["points"]:
            got.setdefault((p["panel"], p["series"]), (str(p["legend"]).lower(), set()))[1].add(str(p["x"]))
        return list(got.values())
    have = series(first)
    out, block, known = [], [], {x.strip() for x in first.splitlines()}
    letter = None
    for raw in more.splitlines() + [""]:
        x = raw.strip()
        if picture_line(raw):
            if x not in known:
                out.append(raw)
            continue
        m = re.match(r"panel\s+\(?([A-Za-z-])\)?$", x)
        if m:
            letter = x
        if re.match(r"(?:panel|axes)\b", x):
            block = [b for b in block if not b.strip().startswith("axes")] if x.startswith("axes") else []
            block.append(raw)
        elif re.match(r"series\s+s\d+\b", x):
            block = [b for b in block if not re.match(r"\s*series\b", b)] + [raw]
        elif re.match(r"s\d+:", x):
            head = [b for b in block if re.match(r"\s*(?:panel|axes)\b", b)]
            named = [b for b in block if re.match(r"\s*series\b", b)]
            new = series("\n".join([*head, *named, raw]))
            if named and new and not any(legend == new[0][0] and len(xs & new[0][1]) >= 0.5 * len(new[0][1]) for legend, xs in have):
                if letter and not any(b.strip().startswith("panel") for b in head):
                    head.insert(0, letter)
                out += [*head, *named, raw]
                have += new
    return first.rstrip() + "\n" + "\n".join(out) if out else first


def numbered(text: str) -> str:
    """A reading with a number before each line on what the image shows, for a second look to name the one it puts right."""
    out, n = [], 0
    for raw in text.splitlines():
        n += bool(picture_line(raw))
        out.append(f"[n{n}] {raw.strip()}" if picture_line(raw) else raw)
    return "\n".join(out)


def rewritten(first: str, more: str) -> tuple[str, str]:
    """(the first reading, with each note the second look wrote again under its number in the new form; what else it says).
    A wrong note must not stay beside the right one. A number without a whole note after it changes nothing. The new form is
    added and the note stays when it is of another panel or shares no word with the note, when the note was already written
    again, and when it has less than half of a long note's words: the rest of it can be right."""
    def said(f: list[str]) -> list[str]:
        return re.findall(r"\w+", " ".join(f[2:]))

    def names(f: list[str]) -> set[str]:
        return {w.lower() for w in said(f) if len(w) > 3 or re.search(r"[A-Z]", w)}
    lines, rest, done = first.splitlines(), [], set()
    at = [i for i, x in enumerate(lines) if picture_line(x)]
    for raw in more.splitlines():
        m = re.match(r"[\s|*`>•-]*(?:\d+[.)]\s+)?[\s*`|]*(?:\[n(\d+)\]|n(\d+)(?=\s*[=:|]))((?:[\s,]*\[n\d+\])*)[\s*`=:|]*(.*)$", raw)
        f = picture_line(m[4]) if m else None
        n = int(m[1] or m[2]) if m else 0
        if f and 1 <= n <= len(at) and n not in done:
            old = picture_line(lines[at[n - 1]])
            if (f[0] in ("-", "", old[0]) or old[0] in ("-", "")) and names(f) & names(old) and (len(said(old)) <= 15 or 2 * len(said(f)) >= len(said(old))):
                lines[at[n - 1]] = " | ".join([old[0] if f[0] in ("-", "") else f[0], *f[1:]])
                done.add(n)
                continue
        rest.append(m[4] if m and (f or m[1]) else raw)
    return "\n".join(lines), "\n".join(rest)


def corrected(first: str, proof: str) -> str:
    """A reading put right by its proof-reading: a series the proof writes again under its own panel and number takes the
    place of the one read first; everything else of the proof is added as :func:`added` does. A correction without a
    readable point changes nothing."""
    def keyed(text: str) -> list[tuple[str, str, str]]:  # (panel, series, line); the series empty for any other line
        out, panel = [], ""
        for raw in text.splitlines():
            m = re.match(r"\s*panel\s+\(?([A-Za-z])\)?\s*$", raw)
            panel = m.group(1).lower() if m else panel
            s = None if picture_line(raw) else re.match(r"\s*(?:series\s+(s\d+)\b|(s\d+)(?:\s+\"[^\"]*\")?\s*:)", raw)
            out.append((panel, (s.group(1) or s.group(2)) if s else "", raw))
        return out
    bare = re.compile(r"\s*series\s+s\d+\s*$")           # a number without a name must not take the place of the named line
    old, new = keyed(first), [x for x in keyed(proof) if not bare.match(x[2])]
    letters = {p for p, s, _ in old if s}
    def home(panel: str) -> str:                         # one plot only: its letter need not be repeated
        return next(iter(letters)) if len(letters) == 1 and panel not in letters else panel
    def points(lines: list[str]) -> int:
        return len(rasterfigure.parse("\n".join(lines))["points"])
    fixes: dict[tuple[str, str], list[str]] = {}
    for p, s, raw in new:
        if s:
            fixes.setdefault((home(p), s), []).append(raw)
    times = {k: sum((p, s) == k and not raw.strip().startswith("series") for p, s, raw in old) for k in fixes}
    fixes = {k: v for k, v in fixes.items() if times[k] == 1 and points(v)}
    head = re.compile(r"\s*s\d+(?:\s+\"[^\"]*\")?\s*:")

    def pairs(raw: str) -> list[list[str]]:
        return [x for x in rasterfigure._pairs(raw[head.match(raw).end():].replace("%", "")) if x]

    def place(x: str):
        x = x.strip().replace("−", "-")
        return float(x) if re.fullmatch(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", x) else x.lower()
    for (p, s), lines in fixes.items():                  # a few points put right are not the whole series
        was = next(raw for q, t, raw in old if (q, t) == (p, s) and not raw.strip().startswith("series"))
        before, after = pairs(was), [x for raw in lines if head.match(raw) for x in pairs(raw)]
        if len(after) >= 0.4 * len(before):
            continue
        at, again, unsure = [place(x[0]) for x in before], {}, []
        for x in after:
            again.setdefault(place(x[0]), []).append(x)
        for k in [k for k, v in again.items() if len(v) != max(1, at.count(k))]:      # a curve that passes there twice: which
            unsure += again.pop(k)                                                    # branch is not said
        both = [again[k].pop(0) if again.get(k) else x for k, x in zip(at, before)] + [x for v in again.values() for x in v]
        line = f"{head.match(was).group()} " + "; ".join(" ".join(y if isinstance(place(y), float) else f'"{y}"' for y in x) for x in both)
        keep = [raw for q, t, raw in old if (q, t) == (p, s)]
        if any(len(x) != 2 for x in before + after) or points([line]) < len(before):       # not for code to join: as it was
            unsure, fixes[p, s] = after, keep
        else:
            fixes[p, s] = [x for x in lines if x.strip().startswith("series")] + [line]
        fixes[p, s] += [f"unsettled \"{s}: read again as {' '.join(x)}, which could not be put in\"" for x in unsure]
    out, done = [], set()
    for p, s, raw in old:
        if (p, s) in fixes:
            if (p, s) not in done:
                done.add((p, s))
                lines = fixes[p, s]
                out += ([] if any(x.strip().startswith("series") for x in lines)
                        else [r for q, t, r in old if (q, t) == (p, s) and r.strip().startswith("series")]) + lines
            continue
        out.append(raw)
    rest = [raw for p, s, raw in new if (home(p), s) not in fixes]
    return added("\n".join(out), "\n".join(rest))


def picture_line(raw: str) -> list[str] | None:
    """The fields of a line on what an image shows, the panel first, however the reader wrote the panel (``a``, ``(a)``,
    ``panel a``, ``a, b``, or none at all); None for any other line."""
    f = [x.strip().strip("*").strip() for x in SPLIT.split(re.sub(r"^\s*(?:[-*•]\s+(?!\|)|\|\s*)?", "", raw.strip().strip("`")))]
    f = f[:-1] if len(f) > 4 and not f[-1] else f
    if len(f) >= 3 and re.fullmatch(r"[RCMO]\*?", f[0]):  # no panel given
        f = ["-", *f]
    return f if len(f) >= 4 and re.fullmatch(r"[RCMO]\*?", f[1]) and not f[0].startswith("<") else None


def in_place(f: dict) -> dict:
    """A fact of a picture whose reader wrote one field too many, so that its number stands where the unit belongs, with
    each field in its place; any other fact as it is."""
    number = r"(?:about |~|≈|[<>≤≥])?\s*[-−+]?\d[\d.,]*(?:\s*(?:–|-|to|and|±)\s*[-−+]?\d[\d.,]*)?"
    letter = re.fullmatch(r"[RCMO]\*?|-|", (f.get("subject") or "").strip())
    value, unit = str(f.get("value") or "").strip(), str(f.get("unit") or "").strip()
    if "picture" in f and (f.get("subject") or "").strip() in ("R", "M") and not unit and len(re.findall(r"[^\W\d_]{3,}", value)) >= 3:
        return {**f, "subject": f["statement"], "statement": value, "value": None}       # the type written twice, and no number
    if "picture" not in f or unit == "1" or not re.fullmatch(number, unit) or re.search(r"\d", value) and len(re.findall(r"[^\W\d_]{3,}", value)) < 3:
        return f                                         # a value that is a number stands where it should
    if letter and re.match(r"\d[spdf]\b|[KLM]\d?\b", f["statement"] or ""):
        letter = None                                    # the element C or O, not the type of the line
    unit, _, rest = str(f.get("context") or "").partition(" | ")
    if len(unit.split()) > 4 or re.search(r"[a-z]{4,}\s+[a-z]{4,}", unit) or re.match(r"(?:at|in|by|near|from|for|on|with)\b", unit):      # a remark, no unit
        unit, rest = "", str(f["context"])
    said = str(f.get("value") or "").strip()
    subject, statement = (f["statement"], said) if letter and said else (f["subject"], f"{f['statement']}: {said}" if said else f["statement"])
    return {**f, "subject": subject, "statement": statement, "value": f["unit"], "unit": unit.strip(" -") or None, "context": rest}


FORM = re.compile(r"\s*(?:panel\b|axes\b|series\b|stack\b|none\b|complete\b|unsettled\b|s\d+\b.*?:|```)", re.I)
ASIDE = re.compile(r"^\W*wait\b|\b(?:first|second|enlarged|this) image\b|\bcut[- ]off\b|\bneighbou?r|\bnot read\b|\breading note\b|\bthis part\b|"
                   r"\bthe (?:crop|reading)\b|\b(?:values?|points?) (?:are|were) read\b", re.I)


def noted(text: str) -> str:
    """A reading with the remarks its reader wrote as plain sentences put in the bar form, so that they are kept as facts.
    Remarks on the reading itself (what was cut off, how a value was read) are left as they are."""
    out, letter = [], "-"
    for raw in text.splitlines():
        m = re.match(r"\s*panel\s+\(?([A-Za-z])\)?\s*$", raw)
        letter = m.group(1) if m else letter
        said = re.match(r"\s*(?:[-*•]\s+)?panel\s+\(?([A-Za-z])\)?\s*[:,.–-]?\s+(?=\S+\s+\S+\s+\S+\s+\S+)(?!.*\s\|\s)", raw, re.I)
        if said:                                         # `panel d: the scale bar reads 2 nm`: a remark that names its panel
            out.append(f"{said.group(1).lower()} | O | the figure | {raw[said.end():].strip()} | - | - | the reader's remark")
            continue
        if re.fullmatch(r"\s*[^|\"]{1,60}:\s*", raw) and not re.match(r"\s*s\d+\b", raw):
            continue                                     # a heading of the answer itself
        x = re.sub(r"^\s*(?:[-*•]\s+|[RCMO]\s*[:.]?\s{1,3}(?=\S))", "", raw).strip()
        if len(re.findall(r"[^\W\d_]{2,}", x)) >= 5 and not FORM.match(raw) and not picture_line(raw) and not ASIDE.search(x):
            raw = f"{letter} | O | the figure | {x.replace(' | ', ', ')} | - | - | the reader's remark"
        out.append(raw)
    return "\n".join(out)


KEPT_KINDS = ("micrograph", "photograph", "map")         # what facts describe but cannot stand for
KINDS = {"micrograph": "micrograph|sem|tem|stem|hrtem|afm|optical|diffraction image|saed", "photograph": "photo",
         "map": "maps?\\b|mapping|heat|contour", "plot": "plot|graph|chart", "spectrum": "spectr|diffractogram", "scheme": "schem|drawing|mechanism",
         "structure": "structure|molecule|model", "table": "table", "fragment": "fragment", "text": "text"}
IMAGES = """Each numbered item describes one part of a scientific figure. Say what kind of image it is, one word each:

micrograph (an SEM, TEM, STEM, AFM or optical image, an electron diffraction image), photograph, map (an element map, a heat map,
a contour or colour-coded map), plot, spectrum, scheme (a drawing, a mechanism, a process, a cell design), structure (a drawn
molecule, crystal or atomic model), table, text, fragment (only an axis, tick labels, a legend or a cut-off edge, without data).

When a part holds more than one kind and one of them is a micrograph, a photograph or a map, say that one. Lines only: `<number>. <kind>`

"""


def key_parts(parts: list[dict], ask) -> tuple[list[dict], list[dict]]:
    """The parts of the figures to keep as images and those facts stand for: kept are micrographs, photographs and maps,
    what could not be read, and plots that gave no values or whose values even the closer reader could not tell; so is a
    part whose kind no answer gives. Each part: ``key``, ``name``, ``panel``, ``region``, ``points``, ``text``, ``unsettled``."""
    seen = [p for p in parts if p["points"] or p["text"].strip()]
    kinds = {}
    for i in range(0, len(seen), 40):
        some = seen[i:i + 40]
        got = ask(IMAGES + "\n\n".join(f"{n}. {'(values are plotted) ' if p['points'] else ''}{' / '.join(p['text'].split(chr(10)))[:600]}"
                                       for n, p in enumerate(some, 1)))
        for n, said in re.findall(r"^\W*(\d+)[.:)]\s*(.+)$", got.lower(), re.M):
            kind = next((k for k, words in KINDS.items() if re.search(rf"\b(?:{words})", said)), None)
            if 1 <= int(n) <= len(some) and kind:
                kinds[id(some[int(n) - 1])] = kind
    keep, drop = [], []
    for p in parts:
        kind = kinds.get(id(p))
        why = ("not read" if not p["points"] and not p["text"].strip() else f"a {kind}" if kind in KEPT_KINDS else
               f"not settled: {'; '.join(p['unsettled'])}" if p["unsettled"] else
               f"a {kind} without values" if kind in ("plot", "spectrum") and not p["points"] else "of no known kind" if kind is None else None)
        if why:
            keep.append({**p, "why": why})
        else:
            drop.append({"key": p["key"], "panel": p["panel"], "why": "its points are recorded" if p["points"] else "only an edge of a panel" if kind == "fragment" else f"a {kind}: described"})
    return keep, drop


def picture_facts(answer: str, key: str, page) -> list[dict]:
    """The facts read from an image that are not plotted points; read by eye once, and marked so."""
    out = []
    for raw in answer.splitlines():
        f = picture_line(raw)
        if f is None:
            continue
        f += ["-"] * (7 - len(f))
        m = re.match(r"(?:panels?\s*)?\(?([A-Za-z])\d?\)?(?=$|[\s,–-])", f[0], re.I)
        panel = m.group(1).lower() if m else ""
        if panel and not re.fullmatch(r"(?:panels?\s*)?\(?[A-Za-z]\)?", f[0], re.I):   # several panels, or a part of one
            f[6] = f"{'' if f[6] == '-' else f[6] + '; '}panels {re.sub(r'(?i)^panels? *', '', f[0])}"
        out.append(in_place({"type": TYPES[f[1][0]], "cited": False, "subject": f[2], "statement": f[3],
                    "value": None if f[4] == "-" else f[4], "unit": None if f[5] == "-" else f[5],
                    "context": "" if f[6] == "-" else " | ".join(f[6:]), "sentences": [], "picture": f"{key}{panel}", "page": page,
                    "read": "by eye, once"}))
    return out


WHOSE = """Each numbered note describes something seen in one figure of a scientific source. Say of which sample, material or system
of the source each note is, for readers who will never see the figure. One line per note, nothing else:

<number> | <name>

The name is one of the list, or, for a thing not on it (a reference material, a cell, a species), the words the caption, the
series or the note itself print for it. A foil, a powder or another reference is itself (`Fe foil`), not the sample or phase it
resembles. Where one sample was treated in several ways or is shown in several states, its name is followed by the one this note
is of, in the list's or the figure's own words (`Cu-300 reduced`). Several: separate them with ` + `. Go by the panel, its caption and its series; a note on
every series of the panel is of all of them. Write `<number> | -` when nothing says whose it is, or when the note is of no sample
(an axis, a scale, a part of a scheme). Never guess."""
REFERENCE = r"\bfoil\b|\bpowder\b(?! (?:XRD|X-ray|diffraction|pattern))|\b(?:reference|standard)\b(?! (?:line|deviation|error|electrode))"
NO_SUBJECT = re.compile(r"[-RM]?\*?|(?:the |this )?(?:whole )?(?:figure|image|panel|plot|picture|map|scheme)(?: \(?([a-z])\)?)?", re.I)
DRAWN = re.compile(r"(?:\W|\b(?:the|a|an|and|of|with|in|line|trace|curve|plot|peak|band|bar|series|symbol|marker|point|label|legend|caption|figure|"
                   r"image|panel|inset|axis|map|region|area|dashed|dotted|solid|filled|hollow|open|left|right|top|bottom|upper|lower|middle|"
                   r"first|second|third|main|black|white|gr[ae]y|red|blue|green|orange|yellow|purple|pink|brown)s?\b)+", re.I)      # names no sample
SAME = str.maketrans("‐‑‒–—−₀₁₂₃₄₅₆₇₈₉⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻", "------01234567890123456789+-")      # one name, set in two ways
NOBODY = ("", "-", "–", "—", "none", "n/a", "unknown", "not stated")


def _within(name: str, text: str) -> bool:
    """Is the name printed there as a name of its own: not ``Cu`` in ``Cu-300``, ``Cu/C`` or ``Cu2+``, nor ``Co`` in ``CO``?"""
    name, text = name.translate(SAME), text.translate(SAME)
    return name.lower() in text.lower() and re.search(
        rf"(?<![\w\-/@+·]){re.escape(name)}(?![\w\-/@+·]|[:.]\w)", text, 0 if len(name) < 5 else re.I) is not None


def name_samples(facts: list[dict], names: list[str], captions: dict[str, str], drawn: list[dict], ask,
                 part: int = 60) -> tuple[list[dict], list[str]]:
    """The facts read from pictures, each with the sample it is of as its subject, and the pictures with notes no answer came
    for. What the reader wrote there (a peak, a line, ``the figure``) goes to the statement. ``names``: the names list;
    ``captions``: by figure key. A name that neither the list nor the figure's own words give is not taken, nor one that
    leaves out a sample the note names itself; the fact then stays as it was read."""
    lines_ = [(re.sub(r"^(?:[-*•]|\d+[.)])\s+", "", x.strip()).split("|")[0].strip(" `"), x) for x in names]
    known = [n for n in dict.fromkeys(n for n, _ in lines_) if n]
    low: dict[str, list[str]] = {}
    for n in known:
        low.setdefault(n.translate(SAME).lower(), []).append(n)

    def listed(x: str) -> str | None:
        same = low.get(x.translate(SAME).lower(), [])
        return x if x in same else same[0] if len(same) == 1 and len(x) > 3 else None

    def split(x: str, by: str) -> list[str]:
        """The names of an answer or a subject; one listed name can hold the separator itself."""
        out: list[str] = []
        for y in [x] if listed(x) else re.split(by, x):
            y = y.strip(" `")
            joined = listed(f"{out[-1]} + {y}") if out else None
            out[-1:] = [joined] if joined else [*out[-1:], y]
        return out
    longest = sorted((n for n in known if len(n) > 1), key=len, reverse=True)

    def parts_of(x: str) -> tuple[list[str], str]:
        """The listed names in an answer such as ``Cu-300 reduced``, and what else it says."""
        found = []
        for n in longest:
            if _within(n, x):
                at = x.translate(SAME).lower().index(n.translate(SAME).lower())
                found.append((at, n))
                x = x[:at] + " " * len(n) + x[at + len(n):]
        return [n for _, n in sorted(found)], x

    def said_there(x: str, near: str) -> bool:
        """Is it a listed name, one with a state the figure's words give, or a name those words print?"""
        if x in known or len(x) > 1 and _within(x, near):
            return True
        found, rest = parts_of(x)
        own = (near + " \n " + " \n ".join(line for n, line in lines_ if n in found)).translate(SAME).lower()
        return bool(found) and all(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", own) for w in re.findall(r"[^\s,;:()]+", rest.translate(SAME).lower())
                                   if re.search(r"\w", w) and w != "and")
    facts = [in_place(f) for f in facts]
    by_figure: dict[str, list[int]] = {}
    for i, f in enumerate(facts):
        if not all(listed(x) for x in split(f["subject"].strip(), r"\s*,\s+|\s+\+\s+|\s+and\s+")):
            by_figure.setdefault(re.match(r"[A-Za-z]*S?\d*(?:@S?\d+)?", f["picture"]).group() or f["picture"], []).append(i)
    words, heads = {}, {}
    for key in by_figure:
        series = list(dict.fromkeys("; ".join(x for x in (f["subject"], f["statement"], f["context"]) if x) for f in drawn
                                    if re.match(rf"{re.escape(key)}(?![\d@])", f.get("figure", ""))))
        words[key] = " \n ".join([captions.get(key) or "", *series])
        heads[key] = f"## {key}\n" + (f"Caption (words of its page can follow it): {captions[key]}\n" if captions.get(key) else "") + (
            "Its series:\n" + "".join(f"- {x}\n" for x in series) if series else "")
    figure = {i: key for key, those in by_figure.items() for i in those}
    of: dict[int, str] = {}
    for again in ("", "b"):                              # what an answer passed over is asked once more
        todo = [i for i in figure if i not in of]
        jobs = [todo[k:k + part] for k in range(0, len(todo), part)]
        tasks = []
        for n, job in enumerate(jobs, 1):
            lines, last = [], None
            for k, i in enumerate(job, 1):
                f = facts[i]
                lines += [heads[figure[i]].rstrip("\n")] if figure[i] != last else []
                last = figure[i]
                lines.append(f"{k}. [{f['picture']}] " + " | ".join(str(f[x] or "-") for x in ("subject", "statement", "value", "unit", "context")))
            tasks.append((f"samples{n}{again}", WHOSE + "\n\n# The list\n\n" + "\n".join(names) + "\n\n# The notes\n\n" + "\n".join(lines)))
        for job, answer in zip(jobs, ask(tasks) if tasks else []):
            for k, said in re.findall(r"(?m)^\W*(\d+)[ \t]*[|:][ \t]*(\S.*?)[ \t]*$", answer):
                if 1 <= int(k) <= len(job):              # numbers of this call only
                    of[job[int(k) - 1]] = said.split(" | ")[0].strip(" `|")
    whose: dict[int, list[str]] = {}
    for i, said in of.items():
        f = facts[i]
        near = words[figure[i]] + " \n " + " \n ".join(str(f[x] or "") for x in ("subject", "statement", "value", "context"))
        got = [listed(x) or x for x in split(said, r"\s+\+\s+") if x.lower() not in NOBODY]
        if got and all(said_there(x, near) and (listed(x) or not DRAWN.fullmatch(x)) for x in got):
            whose[i] = list(dict.fromkeys(got))
    # what counts as a sample: the list also holds methods, electrolytes and symbols
    samples = {n for i, got in whose.items() for x in got for n in (parts_of(x)[0][:1] or [x] * _within(x, words[figure[i]]))}
    samples |= {n for f in [f for i, f in enumerate(facts) if i not in figure] + drawn for n in parts_of(f["subject"])[0][:1]}
    out = []
    for i, f in enumerate(facts):
        got, old = whose.get(i), f["subject"].strip()
        apart = got and not any(re.search(REFERENCE, x, re.I) for x in got) and (       # a foil is not the metal on the list
            re.search(REFERENCE, old, re.I) or re.match(rf"\W*(?:\S+\s+){{0,2}}?(?:{REFERENCE})", f["statement"], re.I))
        if not got or apart or any(_within(x, old) and not any(_within(x, g) for g in got) for x in samples):
            out.append(f)
            continue
        made_of = re.findall(r"\b[A-Z][\w-]*", old) if re.search(REFERENCE, old, re.I) else []
        if made_of and not any(_within(x, g) for x in made_of for g in got):      # another reference than its own
            out.append(f)
            continue
        m = NO_SUBJECT.fullmatch(old)
        if m and (not m.group(1) or f["picture"].endswith(m.group(1).lower())) or old.lower() == ", ".join(got).lower():
            old = ""
        statement = f["statement"] if not old else f"{f['statement']} ({old})" if f["value"] else f"{old}: {f['statement']}"
        out.append({**f, "subject": ", ".join(got), "statement": statement})
    return out, sorted({facts[i]["picture"] for i in figure if i not in of})


def tables_text(tables: dict) -> str:
    out = []
    for key, t in tables.items():
        out.append(f"### {key}: {t['caption']}")
        if not t["rows"]:
            out.append("(cells not read)")
            continue
        out.append("columns: " + " | ".join(f"[{j}] {h}" for j, h in enumerate(t["header"])))
        out += [f"row {i}: " + " | ".join(r) for i, r in enumerate(t["rows"], 1)]
    return "\n".join(out)


# ------------------------------------------------------------------------------------------------ lines to facts
def _ids(text: str, known) -> tuple[list[str], list[str]]:
    """The sentence ids of a field (``3.4,3.6-3.8``): (known, unknown)."""
    out, bad = [], []
    for part in re.split(r"[,;\s]+", text.strip().strip("@")):
        m = re.fullmatch(r"(S?\d+)\.(\d+)[-–](?:(S?\d+)\.)?(\d+)", part)
        if m and m[3] and m[3] != m[1]:                  # from one page to the next
            place = lambda i: (i.startswith("S"), *map(int, i.lstrip("S").split(".")))      # noqa: E731
            a, z = place(f"{m[1]}.{m[2]}"), place(f"{m[3]}.{m[4]}")
            ids = sorted((i for i in known if re.fullmatch(r"S?\d+\.\d+", i) and a <= place(i) <= z), key=place)
            ids = ids if 0 < len(ids) <= 10 else [part]  # a slip in a digit is not a range of pages
        else:
            ids = [f"{m.group(1)}.{n}" for n in range(int(m.group(2)), int(m.group(4)) + 1)] if m else [part] if part else []
        for i in ids:
            (out if i in known else bad).append(i)
    return out, bad


def parse(answer: str, known) -> tuple[list[dict], dict[str, str], list[str]]:
    """The facts, the sentences set aside with their reason, and the lines that could not be read."""
    facts, aside, bad = [], {}, []
    for raw in answer.splitlines():
        line = raw.strip().strip("`").strip()
        if not line or line.startswith(("#", "<")):
            continue
        if re.match(r"[-*•]\s+[^|]+\|\s*[RCMPOKLD]\*?\s*\|", line):   # a fact written as an item of a list is a fact
            line = re.sub(r"^[-*•]\s+", "", line)
        if line.startswith("- ") and len(SPLIT.split(line)) >= 4:        # a fact out of form, not a reason
            bad.append(line)
            continue
        if line.startswith("- "):
            head, _, why = line[2:].partition("|")
            ids, _ = _ids(head, known)
            aside.update((i, why.strip() or "no reason given") for i in ids)
            continue
        f = [x.strip() for x in SPLIT.split(line)]
        f = f[1:] if len(f) > 4 and not f[0] else f      # a line with a bar at each end
        while len(f) > 7 and not f[-1]:
            f.pop()
        if len(f) < 4 or not re.fullmatch(r"[RCMPOKLD]\*?", f[1]):
            if "|" in line:
                bad.append(line)
            continue
        f += ["-"] * (7 - len(f))
        ids, unknown = _ids(f[0], known)
        if not ids:
            bad.append(line)
            continue
        fact = {"type": TYPES[f[1][0]], "cited": f[1].endswith("*"), "subject": f[2], "statement": f[3],
                "value": None if f[4] in ("-", "") else f[4], "unit": None if f[5] in ("-", "") else f[5],
                "context": "" if f[6] in ("-", "") else " | ".join(f[6:]), "sentences": ids}
        if fact["type"] in ("claim", "limitation"):
            fact["strength"] = next((s for s in STRENGTH if fact["context"].lower().startswith(s)), None)
        facts.append(fact)
    return facts, aside, bad


FIELDS = ("sentences", "type", "subject", "statement", "value", "unit", "context")


def changed(f: dict, answer: str) -> str:
    """The fact's line with the fields an answer names (``value=43 | unit=%``) put in; an answer that is a whole line
    is that line, also with some of its fields named (``sentences: 3.4 | type: R | Cu | yield | 43 | %``)."""
    answer = answer.strip("` ")
    names = "|".join(FIELDS)
    named = re.compile(rf"({names})\s*([=:])\s*(.*)$", re.S | re.I)
    parts = [x.strip() for x in SPLIT.split(answer)]
    got = [named.match(x) for x in parts]
    if got[0] and got[0][1].lower() == "sentences" and len(parts) > 3 and got[1] and got[1][1].lower() == "type" and not all(got):
        return " | ".join(m[3].strip() or "-" if m and m[1].lower() == FIELDS[min(n, 6)] else x for n, (m, x) in enumerate(zip(got, parts)))
    at = list(re.finditer(rf"(?:^|\|\s*)({names})\s*[=:]\s*|[;,]\s*({names})[=:]\s*|\s({names})=", answer, re.I))
    last = next((n for n, m in enumerate(at) if (m[1] or m[2] or m[3]).lower() == "context"), len(at))
    at = [m for n, m in enumerate(at) if n <= last or m[1] or m[0].rstrip().endswith((f"{m[2]}=", f"{m[3]}="))]     # a context can say `value = 5`
    if not at or at[0].start():
        return answer
    new = {(m[1] or m[2] or m[3]).lower(): answer[m.end():n.start() if n else None].strip(" |") or "-" for m, n in zip(at, [*at[1:], None])}
    if any(re.search(rf"\b(?:{names})\s*[=:]", v, re.I) for k, v in new.items() if k not in ("context", "statement")):
        return ""                                        # two fields run together: not for code to part
    line = fact_line(f).split(" | ", 6)
    for n, k in enumerate(FIELDS):
        if k in new and n < len(line):
            line[n] = new[k]
    return " | ".join(line)


def fact_line(f: dict) -> str:
    letter = next(k for k, v in TYPES.items() if v == f["type"]) + ("*" if f["cited"] else "")
    return " | ".join([",".join(f["sentences"]), letter, f["subject"], f["statement"], f["value"] or "-", f["unit"] or "-",
                       f["context"] or "-"])


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def copied(statement: str, source: str, n: int = COPIED) -> str | None:
    """The first run of ``n`` words the statement shares with the source, else None."""
    s, src = _words(statement), " " + " ".join(_words(source)) + " "
    return next((" ".join(s[i:i + n]) for i in range(len(s) - n + 1) if f" {' '.join(s[i:i + n])} " in src
                 and sum(len(w) > 2 and w.isalpha() for w in s[i:i + n]) > n // 2), None)


REWORD = """Each numbered line repeats {n} or more words in a row of a published text. Say the same in other words: change the order and the
sentence's build, not only single words. Keep every number, unit, symbol, formula and name exactly, add nothing, leave nothing
out. A caption or a heading becomes a plain statement of what is shown. Lines only: `<number>. <the new wording>`

"""


def reword(facts: list[dict], source: str, ask, rounds: int = 2, part: int = 50) -> int:
    """Statements and contexts that share a run of words with any part of the source put in other words, in place: a new
    wording counts only with the same numbers and without such a run. Returns how many still share one (marked)."""
    text = " " + " ".join(_words(source)) + " "
    runs = {tuple(w) for w in zip(*(text.split()[k:] for k in range(COPIED)))}
    def shares(t: str) -> bool:
        w = _words(t)
        return any(tuple(w[k:k + COPIED]) in runs and sum(len(x) > 2 and x.isalpha() for x in w[k:k + COPIED]) > COPIED // 2
                   for k in range(len(w) - COPIED + 1))
    todo = [(f, k) for f in facts for k in ("subject", "statement", "value", "unit", "context", "check") if f.get(k) and shares(f[k])]
    for _ in range(rounds):
        for i in range(0, len(todo), part):
            some = todo[i:i + part]
            got = ask(REWORD.format(n=COPIED) + "\n".join(f"{n}. {' '.join(f[k].split())}" for n, (f, k) in enumerate(some, 1)))
            for n, new in re.findall(r"^\W*(\d+)[.):]\s*(.+)$", got, re.M):
                if 1 <= int(n) <= len(some):
                    f, k = some[int(n) - 1]
                    new = new.strip().strip("`")
                    if not shares(new) and _amounts(new) == _amounts(f[k]) and new.count("|") == f[k].count("|"):
                        f[k] = new if k != "check" or new.startswith("disputed: ") else f"disputed: {new}"
                        if str(f.get("problem", "")).startswith("copied words"):
                            del f["problem"]
        todo = [(f, k) for f, k in todo if shares(f[k])]
        if not todo:
            break
    left = set()
    for f, k in todo:
        if k == "check":
            f[k] = "disputed: wording withheld"
        elif "place" in f:                               # not a fact: what it is about is enough
            f[k] = f"{'?' if shares(f['place']) else f['place']} | wording withheld"
        else:
            f.setdefault("problem", "copied words: a run of the source's words stays")
            left.add(id(f))
    return len(left)


def _amounts(text: str) -> set[tuple]:
    """The numbers of a text with their signs and the units printed after them."""
    text = re.sub(r"\.\.|±", " ", text)
    return {(tuple(sorted(vals)), m.group(1) if (m := re.match(rf"\s?({UNIT})", text[z:])) else "") for _, z, vals in numbers(text)}


def akin(a: str, b: str) -> bool:
    """Do two subjects name one thing, one of them perhaps with more words? ``Cu-300`` and ``Cu-200`` do not."""
    a_, b_ = set(_words(a)), set(_words(b))
    return a.strip().lower() == b.strip().lower() or bool(a_ and b_) and (a_ <= b_ or b_ <= a_)


def replaces(new: dict, old: str, sentences, value: str | None = None, share: float = 0.5) -> bool:
    """Does a new fact stand for what was refused: ``old``, its words without the subject's? On the same sentence, with its
    value or a good part of its words; on another only with both. In doubt not: what was refused then stays, marked."""
    words, have = set(_stems(old)), set(_stems(" ".join(str(new.get(k) or "") for k in ("statement", "value", "unit", "context"))))
    words -= set(_stems(new["subject"]))
    alike = len(words & have) >= share * len(words) if words else False
    same = bool(value and re.search(r"\d", value)) and _values(value) == _values(new.get("value") or "")
    if set(sentences) & set(new["sentences"]):
        return same and (not words or bool(words & have)) or alike and not (value and re.search(r"\d", value) and new.get("value") is None)
    return same and alike


def _said(f: dict) -> str:
    return " ".join(str(f.get(k) or "") for k in ("subject", "statement", "value", "unit", "context"))


def _values(text: str) -> set[float]:
    return {abs(v) for _, _, vals in numbers(re.sub(r"\.\.|±", " ", text)) for v in vals}


def _has(v: float, among) -> bool:
    return any(abs(v - w) <= 1e-9 * max(1.0, v, w) for w in among)


def _there(text: str) -> set[float]:
    """Every number a passage states, in digits or as a word."""
    return (_values(text) | {abs(v) for _, _, vals in numbers(text) for v in vals}
            | {WORDS[w] for w in re.findall(r"[a-z]+", text.lower()) if w in WORDS})


def cite_again(f: dict, ix: SentenceIndex, near: int = 25) -> bool:
    """A slip in the sentence id, not in the fact (a model may write ``8.12`` for ``9.12``): when the cited sentences
    lack a number of the fact, or it has none and they share almost no word with it, the one sentence within ``near``
    that prints its numbers and shares the most words is cited instead. Never when the cited ones print them all."""
    whole = " ".join(filter(None, (f["subject"], f["statement"], f["value"], f["context"])))
    word = {w for w in _words(whole) if len(w) > 2 and not w[0].isdigit()}
    cited = " ".join(ix.get(s) for s in f["sentences"])
    value, every_number = _values(f["value"] or ""), {abs(v) for _, _, vs in numbers(whole) for v in vs}

    def lacks(vals: set, text: str) -> bool:
        return not all(_has(v, _there(text)) for v in vals)

    def score(text: str) -> int:
        return len(word & set(_words(text)))
    if value and not lacks(value, cited):                # what the fact is about stands there
        return False
    every = [s for p in ix.order for s in ix.ids(p)]
    at = every.index(f["sentences"][0])
    for vals in (every_number | value, value):
        if vals and not lacks(vals, cited):
            return False
        around = [(score(ix.get(s)), s) for s in every[max(0, at - near):at + near + 1]
                  if s not in f["sentences"] and not lacks(vals, ix.get(s))]
        around.sort(key=lambda x: -x[0])
        if not around or (len(around) > 1 and around[1][0] == around[0][0]):
            continue                                     # none, or two as good: not for code to choose
        best, sid = around[0]
        close = abs(every.index(sid) - at) <= 3
        if best >= (1 if vals and close else 3) and best > 2 * score(cited):
            f["sentences"], f["cited_by"] = [sid], "code"
            return True
    return False


SIGNED = re.compile(r"decreas|lower|drop|loss|negative|minus|magnitude|absolute|overpotential|shift|exotherm", re.I)


def problem(f: dict, ix: SentenceIndex) -> str | None:
    """What code finds wrong with a fact: a value its sentences do not print, or words copied from them."""
    source = " ".join(ix.get(s) for s in f["sentences"])
    if f["value"]:
        there = _there(source)
        lost = [v for v in _values(f["value"]) if not _has(v, there)]
        if lost:
            return f"the sentences do not print {', '.join(f'{v:g}' for v in lost)}"
        signed = {v for a, _, vals in numbers(source) for v in vals      # `3 -5 nm` is a range
                  if v >= 0 or not re.search(rf"\d\s?(?:{UNIT})?\s$", source[:a])}
        turned = [v for _, _, vals in numbers(re.sub(r"\.\.|±", " ", f["value"])) for v in vals if v > 0 and -v in signed and v not in signed]
        if turned and not SIGNED.search(" ".join((f["subject"], f["statement"], f["context"]))):
            return f"the sentences print {', '.join(f'{-v:g}' for v in turned)}, with a minus sign"
    for part in (f["subject"], f["statement"], f["value"] or "", f["context"]):
        run = copied(part, source)
        if run:
            return f'copied words: "{run}"'
    return None


def in_tables(sents: list[tuple[str, str]], tables: dict) -> dict[str, list[str]]:
    """The sentences that are a table's rows run into the page text: at least five numbers, four fifths of them cells of a
    table on that page. The table's facts hold them (code writes every cell); with each its numbers that are no cell."""
    cells: dict[str, set] = {}
    for t in tables.values():
        for row in t["rows"]:
            for c in row:
                cells.setdefault(str(t["page"]), set()).update(abs(v) for _, _, vals in numbers(c) for v in vals)
    out = {}
    for sid, text in sents:
        here = cells.get(sid.split(".")[0])
        if here and len(re.findall(r"\b(?:the|was|were|is|are|with|which|than|from|by|and|at|for|we|of|to|in|on|gave|respectively|versus|resulted)\b", text)) < 3:      # not prose
            n = printed(text)
            if len(n) >= 5 and sum(any(_has(abs(v), here) for v in vals) for _, vals in n) >= 0.8 * len(n):
                out[sid] = [p for p, vals in n if not any(_has(abs(v), here) for v in vals)]
    return out


def gaps(inv: dict, facts: list[dict], aside: dict[str, str]) -> tuple[list[str], dict[str, list[str]]]:
    """(the sentences nothing accounts for, {sentence: its numbers no fact citing it holds})."""
    said: dict[str, set] = {}
    for f in facts:
        for s in f["sentences"]:
            said.setdefault(s, set()).update(_values(_said(f)))
    silent, lost, rows = [], {}, dict(inv.get("in_tables") or {})
    for sid, text in inv["sentences"]:
        if sid in inv["references"] or sid in aside:
            continue
        if sid in rows:
            rest = [p for p in rows[sid] if not _values(p) <= said.get(sid, set())]
            if rest:
                lost[sid] = rest
            continue
        if sid not in said:
            if re.search(r"[A-Za-z]{3}|\d", text):
                silent.append(sid)
            continue
        head = inv.get("heads", {}).get(sid, ())
        left = [p for p, vals in printed(text) if p not in head and not any(_has(abs(v), said[sid]) for v in vals)]
        if left:
            lost[sid] = left
    return silent, lost


# ------------------------------------------------------------------------------------------------ tables and figures
LAYOUT = """Say what each table column and each plotted series holds; code writes the values. Lines, nothing else:

T <table> | subject | [n]                      the column naming each row's sample or system (several: [0]+[1])
T <table> | row <n> | <name>                   one per row whose own cell in that column is empty: the name it falls under,
                                               as another row's cell prints it, whole (one name can cover several rows and stand
                                               beside the first or the middle one); `header` for a row that only continues
                                               the header or is the header of the rows below it; `-` if the table does not say
T <table> | cited | [n]                        the column whose entry is a reference: that row is another work's
T <table> | [n] | <property> | <unit or -> | <context: conditions, target product>      one per other column
F <figure panel>:<series> | <subject> | <y property> | <y unit> | <x property> | <x unit> | <context>
F <figure panel>:<series> | not data           only a guide to the eye or a grid line; a fit, a reference pattern, a
                                               threshold and another work's points are data: say which in the context

<figure panel>:<series> is one of the ids listed at the end, exactly as written there (`fig2a:s1`), never a legend.

Take samples, units and conditions from the captions, legends and the text. Every column and every series gets a line."""


def _label(text: str) -> list[str]:
    """[name, unit or -] of an axis label or column header: ``COCE (%)``, ``E / V vs RHE``."""
    m = re.match(r"(.*\S)\s*(?:\(([^()]+(?:\([^()]*\)[^()]*)*)\)|\[([^\]]+)\]|\s/\s*(\S.*))$", text.strip())
    unit = next(filter(None, m.groups()[1:])) if m else ""
    return [m.group(1), unit] if re.match(rf"\W*(?:10\W?[-−⁻\d⁰-⁹]*\s*)?(?:{UNIT}|a\.?\s?u\b|arb|counts|degrees|º|[cdkmnµμ]?m[23]\b)", unit) else [text.strip(), "-"]


def shape(v: list, n: int = 40) -> list[int]:
    """Which vertices of a curve to keep: evenly spaced ones and every turn (peak, dip) of more than 1 % of its height."""
    if len(v) <= n:
        return list(range(len(v)))
    keep = {round(i * (len(v) - 1) / (n - 1)) for i in range(n)}
    ys = [p[1] for p in v]
    least, last, up = 0.01 * (max(ys) - min(ys)), 0, None
    for k in range(1, len(v)):                           # a turn counts once the curve has left it by that much
        if up is not False and ys[k] >= ys[last] or up is False and ys[k] <= ys[last]:
            last = k
        elif abs(ys[k] - ys[last]) > least:
            keep.add(last)
            last, up = k, ys[k] > ys[last]
    return sorted(keep)


@functools.lru_cache(20000)
def _name_keys(name: str) -> tuple:
    """A name as it can be compared: without spaces; without a footnote's mark; and, for one whose indices the page's text
    layer set apart at its end (``CHOH 3`` for CH3OH), (its other characters, those digits)."""
    name = name.translate(SAME).strip(" `")
    bare = re.sub(r"(?<=[\])}])\s*[a-z*†‡]$|\s*[*†‡]$", "", name)
    m = re.fullmatch(r"(\D*[A-Za-z)\]])((?:\s+\d+)+)", bare)
    return re.sub(r"\s", "", name), re.sub(r"\s", "", bare), m and (re.sub(r"\s", "", m[1]), re.sub(r"\s", "", m[2]))


def _printed_as(name: str, cells: list[str]) -> str | None:
    """The one cell of a column that prints this name (:func:`_name_keys`)."""
    whole, bare, _ = _name_keys(name)
    apart = (re.sub(r"\d", "", bare), "".join(re.findall(r"\d", bare)))
    for same in (lambda k: k[0] == whole, lambda k: k[1] == bare, lambda k: k[2] == apart):
        hits = [c for c in cells if whole and same(_name_keys(c))]
        if len(hits) == 1:
            return hits[0]
    return None


def layout_facts(answer: str, inv: dict) -> tuple[list[dict], list[str]]:
    """The facts of the tables' cells and the figures' points from the layout lines, and what stays unexplained."""
    cols: dict[str, dict] = {}
    series: dict[str, list[str]] = {}
    under: dict[tuple[str, int], list[str]] = {}
    for raw in answer.splitlines():
        f = [x.strip() for x in SPLIT.split(raw.strip().strip("`"))]
        if f[0].startswith("T ") and len(f) >= 3:
            if re.match(r"rows?\b", f[1], re.I):          # `row 2`, `rows 2-4`, `rows 2, 3 and 5`
                for m in re.finditer(r"(\d+)(?:\W*(?:[-–]|\bto\b)\W*(\d+))?", f[1]):
                    for n in range(int(m[1]), min(int(m[2] or m[1]), int(m[1]) + 200) + 1):
                        if f[2].strip("` ") not in ("", "-", "–", "—"):
                            under.setdefault((f[0][2:].strip(), n), []).append(f[2].strip("` "))
                continue
            c = cols.setdefault(f[0][2:].strip(), {"subject": [], "cited": None, "columns": {}})
            ns = [int(n) for n in re.findall(r"\[(\d+)\]", f[2] if f[1] in ("subject", "cited") else f[1])]
            if f[1] == "subject":
                c["subject"] = ns
            elif f[1] == "cited":
                c["cited"] = ns[0] if ns else None
            elif ns:
                c["columns"][ns[0]] = [x or "-" for x in (f[2:] + ["-", "-"])[:3]]
        elif f[0].startswith("F ") and len(f) >= 2:
            series[f[0][2:].strip()] = f[1:]
    facts, left = [], []
    for key, t in inv["tables"].items():
        c = cols.get(key)
        if not t["rows"]:
            left.append(f"{key}: its cells were not read")
            continue
        c = c or {"subject": [0], "cited": None, "columns": {}}
        named = {*c["subject"], *c["columns"], *([] if c["cited"] is None else [c["cited"]])}
        if t.get("run_together"):
            left.append(f"{key}: some of its rows are run together: a value there may lack its row")
        left += [f"{key}: row {n}, the first after a page break, may be a header" for n in t.get("unsure", ())]
        wide = max(len(t["header"]), *map(len, t["rows"]))
        header = [*t["header"], *[""] * (wide - len(t["header"]))]       # a row can be wider than its header
        for j, h in enumerate(header):
            if j not in named:                           # its cells are kept under the header as printed
                c["columns"][j] = [*_label(h or f"column {j}"), "the column's header only; no condition was given"]
                left.append(f"{key}: column [{j}] {h} was not explained; its cells are kept under its header")
        printed = {j: list(dict.fromkeys(x for r in t["rows"] if j < len(r) for x in [r[j].strip()] if re.search(r"\w", x))) for j in c["subject"]}
        nameless, over, top = [], {}, True
        for i, row in enumerate(t["rows"], 1):
            def cell(j):
                return row[j].strip() if j is not None and j < len(row) else ""
            said = under.get((key, i), [])
            filled = [x.strip() for x in row if x.strip()]
            named_, values = any(map(cell, c["subject"])), sum(bool(re.match(r"[\s~<>≥≤∼±≈+–−(-]*\d|(?:traces?|n\.? ?d\.?)$", x, re.I)) for x in filled)
            if said and {x.lower() for x in said} == {"header"} and (not values or not named_ and 3 * values < len(filled)):
                left.append(f"{key}: row {i} is a header: {' | '.join(filled)[:600]}")
                over.update({} if top else {j: x.strip() for j, x in enumerate(row) if x.strip()})
                continue
            top = False
            whose, source = {j: cell(j) for j in c["subject"]}, None
            for j in [j for j in c["subject"] if not whose[j]]:      # a name that covers several rows is printed beside one of them
                hits = [h for x in said for y in (x, *re.split(r"\s*[,+]\s+|\s+\+\s*", x)) for h in [_printed_as(y, printed[j])] if h]
                if hits:
                    whose[j] = hits[0]
                    source = next(n for n, r in enumerate(t["rows"], 1) if j < len(r) and r[j].strip() == hits[0])
                    from_ = (source, j)
            if c["subject"] and not whose[c["subject"][0]] and any(cell(j) not in ("", "-", "–", "—") for j in c["columns"]):
                nameless.append(i)
            ref = cell(c["cited"])
            if not ref and source and c["cited"] is not None:        # the reference beside the name is the group's
                ref = (t["rows"][source - 1] + [""] * wide)[c["cited"]].strip()
            cited = bool(re.search(r"\w", ref)) and not re.search(r"this (?:work|study|paper)|present|^n\.?/?a\.?$", ref, re.I)
            for j, (prop, unit, ctx) in c["columns"].items():
                if cell(j) in ("", "-", "–", "—"):
                    continue
                h = header[j] if j < len(header) else ""
                prop = _label(h or f"column {j}")[0] if prop == "-" else prop
                power = re.search(r"[×x]\s*10", h) and "10" not in f"{prop} {unit} {ctx}"
                facts.append({"type": "result", "cited": cited, "subject": ", ".join(filter(None, whose.values()))
                              or f"row {i}", "statement": prop, "value": cell(j), "unit": None if unit == "-" else unit,
                              "context": "; ".join(x for x in (ctx if ctx != "-" else "", f"in the rows under the header {over[j]}" if j in over else "",
                                                             f"the column's header prints a power of ten: {h}" if power else "",
                                                             f"ref {ref}" if cited else "") if x),
                              "sentences": [], "table": f"{key}:{i}:{j}", "page": t["page"],
                              **({"ref": ref} if cited else {}), **({"read": "by eye"} if t.get("by_eye") else {}),
                              **({"problem": "read by eye; the page's text does not print it"}
                                 if {*((i, k) for k in (j, *c["subject"])), *([from_] if source else [])} & set(t.get("doubt", ())) else {})})
        if nameless:
            left.append(f"{key}: rows {', '.join(map(str, nameless))}: no name of their own, and none was given")
    for key, r in inv["figures"].items():
        if r.get("not_read"):
            left.append(f"{key}: {r['not_read']}")
            continue
        left += [f"{key}: part of its reading could not be used ({u[:120]})" for u in r.get("unused_lines") or []]
        for p in r["panels"]:
            name = f"{key}{p['panel']}"
            left += [f"{name}: part of its reading could not be used ({u[:120]})" for u in (p.get("read") or {}).get("problems") or []
                     if re.match(r"line \d+:", u)]
            if p.get("nothing_plotted"):
                left.append(f"{name}: nothing plotted ({p['nothing_plotted'][:80]}); what the image shows is not recorded")
                continue
            if "refused" in p:
                left.append(f"{name}: not read ({p['refused'][:120]})")
                continue
            for s in p["read"]["series"]:
                m = series.get(f"{name}:{s['id']}") or series.get(f"{name}:{s.get('legend')}")
                pts = [[q["x"], q["y"]] for q in s.get("markers", [])] + [[q["x"], q["value"]] for q in s.get("bars", [])
                                                                         if "value" in q]
                for c in s.get("curves", []):
                    v = c["vertices"]
                    pts += [list(v[k]) for k in shape(v)]
                if not pts:
                    left.append(f"{name}:{s['id']} {s.get('legend') or ''}: a series without a readable point")
                    continue
                guide = bool(m) and m[0].lower().startswith("not data")   # kept all the same: that is one model's opinion
                if guide or not m or len(m) < 5:
                    if not guide:
                        left.append(f"{name}:{s['id']}: {len(pts)} points kept, but only the axes say what they are")
                    ax = p["read"].get("axes") or {}
                    m = [s.get("legend") or s["id"], *_label(str(ax.get("y") or "y axis")),
                         *_label(str(ax.get("x") or "x axis")), "perhaps a guide to the eye" if guide else "-"]
                m = (m + ["-"] * 6)[:6]
                facts.append({"type": "result", "cited": False, "subject": m[0], "statement": m[1], "value": None,
                              "unit": None if m[2] == "-" else m[2], "context": "" if m[5] == "-" else m[5],
                              "x": m[3], "x_unit": None if m[4] == "-" else m[4], "points": pts, "sentences": [],
                              "figure": f"{name}:{s['id']}", "page": r.get("page"),
                              "region": p.get("region") or p["read"].get("region"),
                              "read": "by eye" if p["read"].get("raster") else "from the drawing"})
    return facts, left


# ------------------------------------------------------------------------------------------------ the run
BUSY = re.compile(r"\(HTTP (?:429|503|529)\)")


def failure(e: Exception) -> str:
    """What a record may say of a failed call: its kind, never its text, which can hold a key or the source's words."""
    code = {"overloaded_error": 529, "rate_limit_error": 429}.get(getattr(e, "type", None))     # said inside a stream: status 200
    code = code or getattr(e, "status_code", None) or next(iter(re.findall(r"HTTP (\d{3})", str(e))), None)
    why = re.search(r"(?:finish|stop)_reason (\w+)", str(e))
    return type(e).__name__ + (f" (HTTP {code})" if code else f" ({why[1]})" if why else "")


class Recorder:
    """One source's record (module docstring). ``model`` and ``checker``: messages -> text."""

    def __init__(self, folder: Path, model: Model, checker: Model | None = None, workers: int = 4, part: int = PART,
                 gap_parts: int = 3, figure_reader: Model | None = None, openai: bool = False, reads: int = 1,
                 second_claims: bool = False, measure: bool = True, proof: Model | None = None, looks: int = 1,
                 proof_si: bool = False, images: str = "all", figures: bool = True):
        self.measure, self.proof, self.looks, self.proof_si = measure, proof, looks, proof_si
        self.second_claims = second_claims
        self.folder, self.model, self.checker = Path(folder), model, checker or model
        self.workers, self.part, self.gap_parts = workers, part, gap_parts
        self.work = self.folder / "work" / "facts"
        self.work.mkdir(parents=True, exist_ok=True)
        self.unread, self.unlooked, self.reported = [], set(), []
        for p in self.work.glob("*.txt"):                # raw answers an earlier version left beside the record
            p.replace(self.answers / p.name)
        self.calls: list[dict] = []
        self.failed: list[str] = []
        self.guard, self.turns = threading.Lock(), {}    # per model: the line in which calls a busy service refused wait
        self.pictures, self.parts = [], []
        self.images = images
        self.figures = figures                           # False: the text and the tables only, and the record says so
        self.kept = figurestore.keep(self.folder) if figures else None   # the original pictures, and the map put right by them
        if figure_reader is not None:                    # panels only an image shows, read by eye before the inventory
            self.read_panels(figure_reader, openai, reads)
        elif figures:
            self.seen_before()
        self.inv = inventory(self.folder, figures)
        self.ix = self.inv["index"]
        self.body = [(s, t) for s, t in self.inv["sentences"] if s not in self.inv["references"]]
        self.known = {s for s, _ in self.inv["sentences"]}
        self.source = ("You record what a scientific source states as short, separate facts, for readers who will never "
                       "see the source.\n\n# The source, as numbered sentences\n\n" + "\n".join(f"{s} {t}" for s, t in self.body)
                       + "\n\n# Its tables\n\n" + (tables_text(self.inv["tables"]) or "(none)"))

    unread: list[str] = []                               # lines of an answer that could not be read, and that no later answer replaced
    unlooked: set[str] = set()                           # figures read before for their points only
    reported: list[tuple[str, str]] = []                 # what the checker found missing and no fact was then written for

    @property
    def answers(self) -> Path:
        """Where the models' raw answers go: beside the record, not in it, since they can repeat the source's words."""
        d = self.folder / "work" / "fact_answers"
        d.mkdir(parents=True, exist_ok=True)
        return d

    waits = (60, 120, 300)                               # seconds before each further try of a refused call
    patience = 1800                                      # seconds waited for one model in all, so that a run still ends

    def patient(self, model: Model, messages: list[dict]) -> str:
        """A model's answer; a call the service was too busy for (HTTP 429, 503, 529) is tried again after a wait, one such call
        at a time for each model, so that a busy hour does not leave a record incomplete. A model that refused to the last is
        not waited for again until it answers a call."""
        with self.guard:
            state = self.turns.setdefault(id(model), SimpleNamespace(turn=threading.Lock(), closed=False, left=self.patience))

        def tried() -> tuple[str, Exception | None]:
            try:
                got = model(messages)
            except Exception as e:
                if not BUSY.search(failure(e)):
                    raise
                return "", e
            state.closed = False
            return got, None
        got, refused = tried()
        if refused is None:
            return got
        queued = not state.turn.acquire(blocking=False)
        if queued:
            state.turn.acquire()
        try:
            for wait in ((0,) if queued else ()) + self.waits:   # who stood in line has waited already: first try at once
                if state.closed or wait > state.left:
                    break
                if wait:
                    state.left -= wait
                    time.sleep(wait)
                got, refused = tried()
                if refused is None:
                    return got
            state.closed = True
        finally:
            state.turn.release()
        raise refused

    def ask(self, label: str, task: str, model: Model | None = None, system: str | None = None) -> str:
        m, t = model or self.model, time.time()
        messages = [{"role": "system", "content": system or self.source}, {"role": "user", "content": task}]
        for again in (True, False):
            try:
                answer = self.patient(m, messages)
                break
            except Exception as e:                       # an empty answer is asked for once more; one failed call never costs the rest
                answer = getattr(e, "partial", "")
                if again and not answer and re.search(r"no (?:whole answer|text)\b", str(e)):
                    continue
                # a cut answer: a part of the text is asked again in halves, of any other the lines that are whole are kept
                answer = "" if re.fullmatch(r"facts\d+", label) else answer.rpartition("\n")[0]
                self.failed.append(f"{label}: {failure(e)}")
                break
        usage = getattr(getattr(m, "last", None), "usage", None) or {}
        self.calls.append({"label": label, "seconds": round(time.time() - t, 1), **usage})
        (self.answers / f"{label}.txt").write_text(answer, encoding="utf-8")
        return unfenced(answer)

    pictures: list[dict] = []
    parts: list[dict] = []                               # what was read of each part of each figure, for key_images
    images = "all"                                       # the pictures kept: "key" (facts cannot stand for them), "all", "none"

    def key_images(self) -> dict | None:
        """The pictures kept beside the record, cut down to those that facts cannot stand for."""
        if not self.kept or self.images == "all":
            return self.kept
        have = [f["key"] for f in self.kept["kept"]]
        in_map = {f.get("key") for f in (docmap.load(self.folder) or {}).get("figures") or []}
        dropped = [{"key": k, "panel": "", "why": "a badge or portrait"} for k in have if k not in in_map]
        if self.images == "none":
            return figurestore.only(self.folder, [], [{"key": k, "panel": "", "why": "no image is kept"} for k in have])
        keep, drop = key_parts([p for p in self.parts if p["key"] in have], lambda task: self.ask(
            "images", task, system="You sort images by what they show, from short descriptions."))
        seen: dict[str, set] = {}
        for p in self.parts:
            seen.setdefault(p["key"], set()).add(p["panel"])
        read = set(seen) - self.unlooked
        for k, r in self.inv["figures"].items():
            panels = r.get("panels") or []
            left = [x for x in panels if "read" not in x and x.get("panel", "") not in seen.get(k, ()) and not (k in seen and len(panels) == 1)]
            if left:                                     # a panel nobody read: the whole figure is kept
                read.discard(k)
            elif panels and k not in self.unlooked:
                read.add(k)
        keep += [{"key": k, "name": "", "panel": "", "region": None, "why": "not read"} for k in have if k in in_map and k not in read]
        for k in {p["key"] for p in keep}:               # every part of a figure: the figure as it is
            mine = [p for p in keep if p["key"] == k]
            whole = [p for p in mine if not p["name"]]
            if whole and len(mine) > 1:                  # the figure as it is holds its parts
                keep = [p for p in keep if p["key"] != k] + [{**whole[0], "why": "; ".join(dict.fromkeys(p["why"] for p in mine))}]
                continue
            names: dict[str, int] = {}
            for p in mine:                               # two readings can give their parts the same name
                names[p["name"]] = names.get(p["name"], 0) + 1
                if names[p["name"]] > 1:
                    p["name"] = f"{p['name']}_{names[p['name']]}"
            if len(mine) > 1 and not any(d["key"] == k for d in drop):
                keep = [p for p in keep if p["key"] != k] + [{"key": k, "name": "", "panel": "", "region": None,
                                                             "why": "; ".join(dict.fromkeys(p["why"] for p in mine))}]
        return figurestore.only(self.folder, sorted(keep, key=lambda p: (have.index(p["key"]), p["name"])), dropped + drop)

    proof: Model | None = None                           # a closer reader that proof-reads each plotted panel's reading
    proof_si = False                                     # also the panels of the supporting information
    looks = 1                                            # how often an image is read for what it shows besides plotted points

    def part_read(self, job: dict, name: str, region, text: str) -> None:
        """Notes for :meth:`key_images` what one part of a figure gave."""
        if not job:
            return
        r = rasterfigure.parse("\n".join(x for x in text.splitlines() if not picture_line(x)))
        m = re.search(r"^\s*panel\s+\(?([A-Za-z])\)?\s*$", text, re.M)
        shows = [str(r["none"])] if r["none"] else []
        shows += [" ".join(f[2:4]) for f in map(picture_line, text.splitlines()) if f]
        self.parts.append({"job": job["job"], "key": job.get("figure") or job["job"], "name": name, "panel": m.group(1).lower() if m else job.get("panel") or "",
                           "region": region, "points": len(r["points"]), "text": "\n".join(shows),
                           "unsettled": [x.strip(' "') for x in re.findall(r"(?m)^\s*unsettled\b(.*)$", text)]})

    def took(self, job: str, lines: str, by_key: dict) -> None:
        key = next((k for k in sorted(by_key, key=lambda k: -len(k or "")) if k and job.startswith(k)), job)
        self.pictures += picture_facts(lines, key, (by_key.get(key) or {}).get("page"))

    def seen_before(self, again: bool = False) -> None:
        """What an earlier run saw on the images beside the points. A figure of which a call failed then is read once more
        (``again``: there is a reader), or leaves this record incomplete too."""
        d = self.folder / "work" / "figures" / "raster"
        by_key = {f.get("key"): f for f in (docmap.load(self.folder) or {}).get("figures") or []}
        for j in json.loads((d / "jobs.json").read_text(encoding="utf-8")) if (d / "jobs.json").is_file() else []:
            job, was = j["job"], self.answers / f"picture_{j['job']}.json"
            if not (d / f"{job}.r1.txt").is_file():
                continue
            said = json.loads(was.read_text(encoding="utf-8")) if was.is_file() else None
            if said and said.get("failed") and again:
                (d / f"{job}.r1.txt").unlink()
                continue
            if said is None:
                self.unlooked.add(j.get("figure") or job)
                continue
            self.took(job, "\n".join(said["lines"]), by_key)
            self.parts += said["parts"]
            if said.get("failed"):
                self.failed.append(f"figure: a part of {job} was not read by the earlier run")

    def read_panels(self, reader: Model, openai: bool, reads: int) -> None:
        def look(messages, by: Model | None = None):
            by, t = by or reader, time.time()
            try:
                return self.patient(by, messages)
            except Exception as e:                       # an unread panel is listed as unread, not a failed run
                self.failed.append(f"figure: {failure(e)}")
                return ""
            finally:
                self.calls.append({"label": "figure", "seconds": round(time.time() - t, 1),
                                   **(getattr(getattr(by, "last", None), "usage", None) or {})})
        read_tables(self.folder, lambda m: look(m, self.proof), openai)    # the closer reader: a cell one column off is a wrong fact
        rasterfigure.jobs(self.folder, figurerows.read_figures(self.folder))
        listed = self.folder / "work" / "figures" / "raster" / "jobs.json"
        if not self.measure and listed.is_file():        # a reader closer than the page's pixels let code measure
            listed.write_text(json.dumps([dict(j, measure=False) for j in json.loads(listed.read_text(encoding="utf-8"))], indent=1),
                              encoding="utf-8")
        partly: set[str] = set()                         # the figures of which a call failed: read again by the next run
        by_key = {f.get("key"): f for f in (docmap.load(self.folder) or {}).get("figures") or []}

        def by_pieces(job: dict, prompt: str) -> str:
            """A figure of several panels, each read on its own and measured on its own image; one text for them all."""
            def one(piece):
                asked = f"{prompt}{piece}{getattr(reader, 'model', '')}{getattr(self.proof, 'model', '')}{self.looks}{self.proof_si}"
                same = self.answers / f"piece_{hashlib.sha256(asked.encode() + Path(piece).read_bytes()).hexdigest()[:20]}.txt"
                if same.is_file():                       # read whole by an earlier run, of which another piece failed
                    return same.read_text(encoding="utf-8")
                lost, got = [], look([{"role": "user", "content": rasterfigure.part_content(prompt + PICTURE, Path(job["png"]), Path(piece), openai)}])
                lost.append(not got.strip())
                got = noted(rasterfigure.relettered(unfenced(got)))
                plotted = re.search(r"^\s*s\d+\b[^|]*:", got, re.M)
                if self.proof is not None and plotted and (self.proof_si or not str(job.get("page")).startswith("S")):
                    n = max((int(x) for x in re.findall(r"^\s*series\s+s(\d+)", got, re.M)), default=0) + 1
                    said = look([{"role": "user", "content": rasterfigure.part_content(
                        prompt + PICTURE + rasterfigure.PROOF.replace("{n}", f"s{n}").replace("{reading}", numbered(got)[:24000]),
                        Path(job["png"]), Path(piece), openai)}], self.proof)
                    lost.append(not said.strip())
                    got, said = rewritten(got, unfenced(said))
                    got = corrected(got, noted(rasterfigure.relettered(unfenced(said))))
                elif self.looks > 1 and got.strip():     # the same part once more, for what the first reading passed over
                    n = max((int(x) for x in re.findall(r"^\s*series\s+s(\d+)", got, re.M)), default=0) + 1
                    said = look([{"role": "user", "content": rasterfigure.part_content(
                        prompt + PICTURE + rasterfigure.MISSED.replace("{n}", f"s{n}").replace("{reading}", got[:16000]),
                        Path(job["png"]), Path(piece), openai)}])
                    lost.append(not said.strip())
                    got = added(got, noted(rasterfigure.relettered(unfenced(said))))
                if any(lost):
                    partly.add(job["job"])
                else:
                    same.write_text(got, encoding="utf-8")
                return got
            with ThreadPoolExecutor(self.workers) as pool:
                texts = rasterfigure.lettered(list(pool.map(one, job["pieces"])))
            if not any(t.strip() for t in texts):
                self.part_read(job, "", None, "")
                return ""
            for n, (place, t) in enumerate(zip(job.get("places") or [job["region"]] * len(texts), texts), 1):
                self.part_read(job, f"p{n}", place, t)
            texts = [re.sub(r"(?m)^\s*unsettled\b.*$\n?", "", t) for t in texts]
            rasterfigure._joined(Path(job["png"]), [Path(p) for p in job["pieces"]], job.get("places") or [None] * len(texts),
                                 ["\n".join(x for x in t.splitlines() if not picture_line(x)) for t in texts],
                                 job.get("measure", True))
            out = []
            for t in texts:                              # a line on the picture that names no panel takes its piece's
                m = re.search(r"^\s*panel\s+\(?([A-Za-z])", t, re.M)
                letter = m.group(1) if m else "-"
                for x in t.splitlines():
                    f = picture_line(x)
                    out.append(" | ".join([letter, *f[1:]]) if f and f[0] in ("-", "") else x)
            return "\n".join(out)

        listed_jobs = {j["job"]: j for j in (json.loads(listed.read_text(encoding="utf-8")) if listed.is_file() else [])}

        self.seen_before(again=True)

        def look_at_all(messages):
            """The first reading: the points, and in the same call what else the image shows."""
            content = [dict(c) for c in messages[0]["content"]]
            text = next(c for c in content if c["type"] == "text")
            job = re.search(r"figure panel `([^`]+)`", text["text"]).group(1)
            pieces = listed_jobs.get(job, {}).get("pieces")
            asked = text["text"]
            text["text"] += PICTURE
            got = by_pieces(listed_jobs[job], asked) if pieces else look([{"role": "user", "content": content}])
            if not pieces and not re.search(r"^\s*s\d+:", got, re.M) and re.search(r"^\s*none\b.*\b(?:plot|curve|versus|vs|axis|axes|bar chart)", got, re.M | re.I):
                content[-1 if content[-1]["type"] == "text" else 0]["text"] += ("\n\nThe image does plot values: give its axes and "
                                                                                "series lines; an unlettered plot needs no `panel` line.")
                got = look([{"role": "user", "content": content}])
            if not pieces:
                got = rasterfigure.relettered(unfenced(got))
                j = listed_jobs.get(job, {})
                self.part_read(j, j.get("panel") or "", j["region"] if j.get("panel") else None, noted(got))
            lines = noted(got).splitlines()
            first = other = [x for x in lines if picture_line(x)]
            if self.looks > 1 and got.strip() and not pieces:  # the same image once more, with what is already noted
                again = [c for c in messages[0]["content"] if c["type"] != "text"]
                more = look([{"role": "user", "content": [*again, {"type": "text", "text": LOOK_AGAIN + numbered(noted(got))[:24000]}]}])
                partly.update([] if more.strip() else [job])
                now, more = rewritten("\n".join(other), unfenced(more))
                other = [*now.splitlines(), *(x for x in more.splitlines() if picture_line(x))]
            self.took(job, "\n".join(other), by_key)
            (self.answers / f"picture_{job}.json").write_text(json.dumps(
                {"lines": other, "failed": job in partly, "parts": [p for p in self.parts if p.get("job") == job]}, ensure_ascii=False), encoding="utf-8")
            return "\n".join(x for x in lines if x not in first)
        rasterfigure.read(self.folder, look_at_all, 1, openai=openai, workers=self.workers, apart=False)
        for p in (self.folder / "work" / "figures" / "raster").glob("*.r1.txt"):
            one = rasterfigure.parse(p.read_text(encoding="utf-8"))
            if reads > 1 and one["none"] is not None and not one["points"]:         # nothing plotted: no second reading to compare
                p.with_name(p.name.replace(".r1.", ".r2.")).write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
        rasterfigure.read(self.folder, look, reads, openai=openai, workers=self.workers, apart=False)
        self.pictures.sort(key=lambda f: f["picture"])
        for p in (self.folder / "work" / "figures" / "raster").glob("*.r?.txt"):
            if not p.stat().st_size:                     # a failed reading: tried again by the next run
                p.unlink()

    def many(self, jobs: list) -> list[str]:
        with ThreadPoolExecutor(self.workers) as pool:
            return list(pool.map(lambda j: self.ask(*j), jobs))

    def run(self) -> dict:
        names = self.ask("names", "List the names this source uses for its samples, materials, devices, methods, "
                         "electrolytes, models and symbols, and the conditions that hold for a whole series of "
                         "tests. One line each, nothing else: `<short name to use> | <what it is, in a few words> | "
                         "<sentence ids>`. One name per thing, spelled as the source spells it, never a synonym; at most 40 lines.")
        head = f"{RULES}\n\n# The names to use\n\n{names}\n\n# The format\n\n{FORMAT}\n\n"
        parts = [self.body[i:i + self.part] for i in range(0, len(self.body), self.part)]
        def write(label: str, p: list) -> tuple[str, str]:
            return (label, head + f"# Your task\n\nWrite the facts of sentences {p[0][0]} to {p[-1][0]} (in the order "
                    "of the source), and only of those; every one of them is on a fact line or a `- ` line. Copy each id "
                    "exactly from the sentence's own line. Lines only.")
        jobs = [write(f"facts{k}", p) for k, p in enumerate(parts, 1)]
        if self.inv["tables"] or self.figures and self.inv["figures"]:
            jobs += self.layouts(names)
        got = self.many(jobs)
        said = "\n".join(got[len(parts):])
        del got[len(parts):]
        for k, p in enumerate(parts, 1):                 # a part too long for one answer: its halves, each on its own
            if len(p) > 1 and not got[k - 1].strip():
                failed, n = [x for x in self.failed if not x.startswith(f"facts{k}: ")], len(p) // 2
                halves = self.many([write(f"facts{k}a", p[:n]), write(f"facts{k}b", p[n:])])
                got[k - 1] = "\n".join(halves)
                if all(h.strip() for h in halves):       # nothing of the part is missing any more
                    self.failed = [x for x in self.failed if x in failed or re.match(rf"facts{k}[ab]: ", x)]
        drawn, left = layout_facts(said, self.inv)
        lacking = [x for x in left if "only the axes say" in x or "was not explained" in x or "none was given" in x]
        if lacking:                                      # an answer that stopped short: asked once more, for the rest only
            only = {re.split(r": |:s\d", x)[0] for x in lacking}
            said += "\n" + "\n".join(self.many([(f"{label}b", task + "\n\n# Only these are still to describe\n\n" + "\n".join(
                x.split(": ")[0] + (f" {x.split(': ', 1)[1]}" if re.search("column|: rows ", x) else "") for x in lacking
                if re.split(r": |:s\d", x)[0] in only & named)) for label, task, named in self.laid if only & named]))
            drawn, left = layout_facts(said, self.inv)
        facts, aside, bad = parse("\n".join(got), self.known)
        facts, aside, bad = self.close(head, facts, aside, bad)
        if self.second_claims:
            facts += self.claims(head, facts)
        facts = self.fill(head, facts, aside)
        facts = self.check(head, facts)
        shown = {re.match(r"[A-Za-z]+\d+", f["picture"]).group() for f in self.pictures if re.match(r"[A-Za-z]+\d+", f["picture"])}
        left = [f"{x.split(';')[0]}; {'its contents are recorded by eye' if x.split(':')[0] in shown else 'not recorded'}"
                if "nothing plotted" in x else x for x in left]
        left += [f"{p['key']}{p['panel']}: not settled: {x}" for p in self.parts for x in p["unsettled"]]
        self.kept = self.key_images()
        captions = {f["key"]: docmap.caption_text(self.folder, f) for f in (docmap.load(self.folder) or {}).get("figures") or [] if f.get("key")}
        self.pictures, open_ = name_samples(self.pictures, [x for x in names.splitlines() if "|" in x], captions, drawn, lambda jobs: self.many(
            [(label, task, None, "You say which sample each note on a figure is of.") for label, task in jobs]))
        left += [f"{x}: a note on it may lack its sample: no answer said whose it is" for x in open_]
        return self.record(names, facts, drawn + self.pictures, aside, bad, left)

    SERIES = 60                                          # series of one layout call: a long list is answered in part

    def layouts(self, names: str) -> list[tuple]:
        """The calls that say what each table column and series holds; kept in ``laid`` with the panels and tables of each."""
        groups: list[tuple[dict, dict, list]] = [({}, {}, [])]
        for k, t in self.inv["tables"].items():
            if t["rows"]:
                groups[0][1][k] = t
        for k, r in self.inv["figures"].items() if self.figures else ():
            ids = [f"{k}{p['panel']}:{s['id']}" for p in r.get("panels") or [] for s in (p.get("read") or {}).get("series", [])]
            if groups[-1][2] and len(groups[-1][2]) + len(ids) > self.SERIES:
                groups.append(({}, {}, []))
            groups[-1][0][k] = r
            groups[-1][2].extend(ids)
        self.laid = []
        for n, (figs, tables, ids) in enumerate(groups, 1):
            self.laid.append((f"layout{n}", f"{LAYOUT}\n\n# The names to use\n\n{names}\n\n# The figures read\n\n"
                              f"{figurerows.summary(figs) if figs else '(none)'}\n\n# The series ids\n\n{', '.join(ids) or '(none)'}\n\n"
                              f"# The tables\n\n{', '.join(tables) or '(none)'}", {*tables, *(x.split(":")[0] for x in ids)}))
        return [(label, task) for label, task, _ in self.laid]

    laid: list[tuple] = []

    def close(self, head: str, facts: list, aside: dict, bad: list, rounds: int = 2) -> tuple[list, dict, list]:
        """The gaps pass: what nothing accounts for, and the lines code refused, sent back; what a model skipped, once more."""
        self.explained = {}
        for f in facts:
            cite_again(f, self.ix)
        refused = [(f, why) for f in facts for why in [problem(f, self.ix)] if why]
        for turn in range(rounds):
            wrong = {id(f) for f, _ in refused}
            kept = [f for f in facts if id(f) not in wrong]
            silent, lost = gaps(self.inv, kept, aside)
            items = [(s, "nothing recorded") for s in silent] + [(s, "numbers not recorded: " + ", ".join(n))
                                                                 for s, n in lost.items() if s not in self.explained]
            sent = bad
            if turn == 0:
                items += [(f["sentences"][0], f"write this line again ({why}): {fact_line(f)}") for f, why in refused]
                items += [("?", f"this line was not in the format: {b}") for b in bad]
            if not items or self.gap_parts < 1:
                self.unread += bad if turn == 0 else []
                facts = kept + [{**f, "problem": why} for f, why in refused]
                break
            order = {s: i for i, (s, _) in enumerate(self.inv["sentences"])}
            items.sort(key=lambda x: order.get(x[0], 1e9))
            k = max(25, -(-len(items) // (self.gap_parts if turn == 0 else 1)))
            got = self.many([(f"gaps{turn * self.gap_parts + n}", head + "# Your task\n\nThe record misses these. For each write the missing fact lines "
                              "(only what is missing), or, when a sentence or a number is no fact, `- <sentence> | <reason>`. "
                              "Every item gets a line; a list of values is one line per value.\n\n"
                              + "\n".join(f"{s}: {why}" + (f"\n   ({self.ix.get(s)})" if s in self.known else "") for s, why in items[i:i + k]))
                             for n, i in enumerate(range(0, len(items), k), 1)])
            more, out, bad = parse("\n".join(got), self.known)
            for f in more:
                cite_again(f, self.ix)
                why = problem(f, self.ix)
                if why:
                    f["problem"] = why
            back, free = [], list(more)
            for f, why in refused:                       # one new line stands for one refused; what none stands for is kept, marked
                new = next((x for x in free if akin(x["subject"], f["subject"]) and replaces(x, f"{f['statement']} {f['value'] or ''}", f["sentences"], f["value"])), None)
                if new:
                    free.remove(new)
                else:
                    back.append({**f, "problem": why})
            if turn == 0:
                self.unread += [b for b in sent if not any(replaces(x, b, re.findall(r"S?\d+\.\d+", b.partition("|")[0]), share=0.6) for x in more)]
            self.unread += bad
            facts, refused = kept + more + back, []
            self.explained.update({s: why for s, why in out.items() if s in lost})
            aside.update({s: why for s, why in out.items() if s in silent})
        return facts, aside, bad

    explained: dict[str, str] = {}

    def fill(self, head: str, facts: list, aside: dict) -> list[dict]:
        """What the facts of a sentence leave out of it (:func:`thin`)."""
        lost = thin(self.body, facts, {*aside.keys() - held_back(self.body, aside), *self.inv.get("in_tables", ())})
        self.thin = len(lost)
        if not lost or self.gap_parts < 1:
            return facts
        by: dict[str, list] = {}
        for f in facts:
            for s in f["sentences"]:
                by.setdefault(s, []).append(f)
        items = [f"{s}: {self.ix.get(s)}\n" + "".join(f"   has: {fact_line(f).split(' | ', 1)[1]}\n" for f in by.get(s, ()))
                 + f"   in no fact: {', '.join(w)}" for s, w in lost.items()]
        k = max(40, -(-len(items) // self.gap_parts))
        got = self.many([(f"thin{n}", head + "# Your task\n\nEach sentence below has facts (`has:`) that leave something of it out; the words after "
                          "`in no fact` point to it. Write a fact line for every detail of the sentence that its facts do not give (a reason, a "
                          "purpose, a comparison, a method, a condition, a sequence, an exception, a second finding), in as few lines as "
                          "hold them. Write nothing for a sentence whose facts say it all in other words, never repeat a fact, and write `none` when no detail is missing at all.\n\n"
                          + "\n".join(items[i:i + k])) for n, i in enumerate(range(0, len(items), k), 1)])
        new, _, bad = parse("\n".join(got), self.known)
        self.unread += bad
        for f in new:
            f["from"] = "thin sentence"
            cite_again(f, self.ix)
            why = problem(f, self.ix)
            if why:
                f["problem"] = why
        self.filled = len(new)
        return facts + new

    thin = filled = 0

    def claims(self, head: str, facts: list) -> list[dict]:
        """The checker model's own list of the claims; the lines of those the record lacks."""
        own = self.ask("claims", "List every claim, conclusion, interpretation, proposed mechanism, prediction and stated "
                       "limitation this source makes (abstract, results, discussion and conclusions). One line each, in "
                       "your own words: `<sentence ids> | <the claim> | <shown, suggested or speculated>`. Lines only.",
                       self.checker)
        by: dict[str, list] = {}
        for f in facts:
            for sid in f["sentences"]:
                by.setdefault(sid, []).append(f)
        listed = []
        for x in own.splitlines():
            ids, _ = _ids(x.partition("|")[0], self.known)
            if ids:
                near = {id(f): f for sid in ids for f in by.get(sid, [])}.values()
                listed.append(f"{len(listed) + 1}. {x.strip()}\n" + ("\n".join(
                    f"   recorded: {f['subject']}: {f['statement']} {f['value'] or ''} {f['unit'] or ''}; {f['context']}"
                    for f in near) or "   recorded: nothing on these sentences"))
        if not listed:
            self.second_reading = {"listed": 0, "added": 0}
            return []
        got = self.ask("claims_missing", head + "# Your task\n\nA second reader listed the source's claims; under each is what "
                       "the record already says from the same sentences:\n\n" + "\n".join(listed)
                       + "\n\nMost are recorded already, in other words. Write a fact line (type K or L) ONLY for a claim "
                       "whose content no recorded line gives, nothing for the others. Write `none` when all are there.")
        new, _, bad = parse(got, self.known)
        self.unread += bad
        self.second_reading = {"listed": len(listed), "added": len(new)}
        for f in new:
            f["from"] = "second reading"
            why = problem(f, self.ix)
            if why:
                f["problem"] = why
        return new

    second_reading: dict = {}

    def check(self, head: str, facts: list) -> list[dict]:
        """Each part of the text read by the checker beside the facts recorded from it: the wrong ones are corrected once,
        dropped or marked, and what the part states that no fact says is added."""
        system = CHECK
        order = {s: i for i, (s, _) in enumerate(self.body)}
        chunks = []
        for i in range(0, len(self.body), self.part):
            part = self.body[i:i + self.part]
            ids = {s for s, _ in part}
            chunks.append((part, [f for f in facts if next((s for s in f["sentences"] if s in order), None) in ids]))
        tabled = set(self.inv.get("in_tables", ()))      # a table's rows run into the text: code has every cell

        def beside(part: list, c: list) -> str:
            """The sentences, each with the facts that cite it first right under it: a reader then misses far less."""
            under: dict[str, list] = {}
            for n, f in enumerate(c):
                under.setdefault(next(s for s in f["sentences"] if s in order), []).append(f"   {n}. {fact_line(f).split(' | ', 1)[1]}")
            return "\n".join("\n".join([f"[{s}] {t}", *under.get(s, ())]) for s, t in part if s not in tabled or s in under)
        jobs = [(f"check{k}", "# The sentences, each with its facts\n\n" + beside(part, c)
                 + "\n\n# Now the answer\n\nOnly `MISSING ...`, `<number>: WRONG ...` and `<number>: CITE ...` lines, or `none`.",
                 self.checker, system)
                for k, (part, c) in enumerate(chunks, 1)]
        wrong, missing = [], []
        for (_, c), ans in zip(chunks, self.many(jobs)):
            for m in re.finditer(r"^\W*(\d+)\W+WRONG\b[:\s]*(.*)$", ans, re.M):
                if int(m.group(1)) < len(c):
                    wrong.append((c[int(m.group(1))], m.group(2).strip()))
            for m in re.finditer(r"^\W*(\d+)\W+CITE\W+(.+)$", ans, re.M):
                ids = [s for s in re.findall(r"S?\d+\.\d+", m.group(2)) if s in order]
                if int(m.group(1)) < len(c) and ids:
                    f = c[int(m.group(1))]
                    was = f["sentences"]
                    f["sentences"] = ids
                    if problem(f, self.ix) and not f.get("problem"):   # the value is not there: as it was
                        f["sentences"] = was
                    elif ids != was:
                        f["cited_by"] = "checker"
                        self.recited += 1
            missing += [(m.group(1), m.group(2).strip()) for m in
                        re.finditer(r"^\W*MISSING\W+(S?\d+\.\d+)(?:\s*,\s*S?\d+\.\d+(?=\s*[,|:]))*\s*[|:;,]?\s*(?:[–-](?!\d)\s*)?(.+)$", ans, re.M) if m.group(1) in order and m.group(1) not in tabled]
        self.missing = len(missing)
        if missing:
            got = self.ask("missing", head + "# Your task\n\nA second reader says the record lacks these. Write the fact lines "
                           "for each that the sentence does state; nothing for one it does not.\n\n"
                           + "\n".join(f"{s}: {what}" for s, what in missing))
            new, _, bad = parse(got, self.known)
            self.unread += bad
            free = list(new)
            for s, what in missing:                      # one new fact answers one item
                hit = next((f for f in free if replaces(f, what, [s], share=0.34)), None)
                free = [f for f in free if f is not hit]
                self.reported += [] if hit else [(s, what)]
            for f in new:
                if set(f["sentences"]) <= tabled:
                    continue
                cite_again(f, self.ix)
                why = problem(f, self.ix)
                facts.append({**f, "from": "second reading", **({"problem": why} if why else {})})
        self.flagged = len(wrong)
        wrong += [(f, f["problem"] + ("; say it in your own words" if f["problem"].startswith("copied") else
                                      "; cite the sentence that does, or give the value as printed")) for f in facts
                  if f.get("problem") and not any(f is g for g, _ in wrong)]
        if not wrong:
            return facts
        got = self.ask("fixes", head + "# Your task\n\nA checker says these lines are wrong. For each, in order, answer only what "
                       "changes: `<number>: <field>=<the field as it should be> | <field>=...`, the fields being sentences, type, "
                       "subject, statement, value, unit, context; `<number>: keep` when the line is right as it is; or "
                       "`<number>: drop` when the source does not say it. Never write a whole line again.\n\n"
                       + "\n".join(f"{n}: {fact_line(f)}\n   checker: {why}" for n, (f, why) in enumerate(wrong)))
        answers = {int(m.group(1)): m.group(2).strip() for m in re.finditer(r"^\W*(\d+):\s*(.+)$", got, re.M)}
        gone = set()
        for n, (f, why) in enumerate(wrong):
            a = answers.get(n, "")
            new, _, _ = parse(changed(f, a), self.known)
            if new and not problem(new[0], self.ix):
                f.clear()
                f.update(new[0], check="corrected")
            elif re.match(r"drop\b", a, re.I):
                gone.add(id(f))
            elif not f.get("problem"):
                f["check"] = f"disputed: {why}"
        self.dropped = len(gone)
        return [f for f in facts if id(f) not in gone]

    flagged = dropped = missing = recited = 0

    def record(self, names: str, facts: list, drawn: list, aside: dict, bad: list, left: list) -> dict:
        seen, out = {}, []
        for f in facts + drawn:
            key = json.dumps([f.get(k) for k in ("type", "cited", "subject", "statement", "value", "unit", "context", "table", "figure", "picture")])
            if key not in seen:
                seen[key] = {"id": f"f{len(out) + 1}", **f, "sentences": list(f["sentences"])}
                out.append(seen[key])
            else:                                        # said twice: one fact that rests on both places
                seen[key]["sentences"] += [s for s in f["sentences"] if s not in seen[key]["sentences"]]
            if "problem" not in f:
                seen[key].pop("problem", None)
        for f in out:                                    # the reason without the words themselves
            if str(f.get("problem", "")).startswith("copied words"):
                f["problem"] = "copied words: a run of the source's words stays"
        left = [re.sub(r"(: column \[\d+\]) .* was not explained", r"\1 was not explained", x) for x in left]
        # what else the record says of the source, by the same rule; ``place`` stays when no other wording is found
        listed = [{"place": x.split("|")[0].strip()[:60], "statement": x} for x in names.splitlines() if "|" in x]
        unread = [{"place": x.split("|")[0].strip()[:60], "statement": x} for x in dict.fromkeys(self.unread)]
        reported = [{"place": s, "statement": f"{s}: {what}"} for s, what in self.reported]
        why = {s: {"place": s, "statement": x} for s, x in aside.items()}
        why.update({s: {"place": s, "statement": x} for s, x in self.explained.items()})
        still = reword(out + listed + unread + reported + list(why.values()), "\n".join(t for _, t in self.body), lambda task: self.ask(
            "reword", task, system="You put short technical statements in other words without changing what they say."))
        silent, lost = gaps(self.inv, facts, aside)
        open_ = {s: n for s, n in lost.items() if s not in self.explained}
        heads = self.inv["heads"]
        total = {s: [x for x in printed(t) if x[0] not in heads.get(s, ())] for s, t in self.body}
        src = json.loads((self.folder / "source.json").read_text(encoding="utf-8")) if (self.folder / "source.json").is_file() else {}
        n_all = sum(map(len, total.values()))
        n_open = sum(map(len, open_.values())) + sum(len(total.get(s, ())) for s in silent)
        n_aside = sum(len(total.get(s, ())) for s in aside if s not in {x for f in facts for x in f["sentences"]})
        n_no = sum(len(lost[s]) for s in self.explained if s in lost)
        read = {"pdf_sha256": (src.get("read") or {}).get("pdf_sha256"), "text_sha256": text_sha256(self.folder)}
        rec = {"format": "scale-fact-record/0", "source": {**{k: src.get(k) for k in ("doi", "slug")}, **{k: v for k, v in read.items() if v}},
               "title": (src.get("metadata") or {}).get("title"), "names": [x["statement"] for x in listed],
               "facts": out,
               "not_captured": {"sentences": silent, "numbers": open_, "tables_and_figures": left + [
                                    f"{k}: read before for its points only; what else it shows is not recorded" for k in sorted(self.unlooked)],
                                "lines_not_read": [x["statement"] for x in unread],
                                "reported_missing": [x["statement"] for x in reported],
                                "running_heads": sum(map(len, heads.values()))},
               "figures": self.kept,                      # the original pictures, kept in work/facts/figures
               "complete": not self.failed and (self.figures or not self.inv["figures"]) and all(t["rows"] for t in self.inv["tables"].values()),
               # False: a call failed twice, the figures were not opened or a table was not read, so a part is missing; keep the paper
               "set_aside": {**{s: why[s]["statement"] for s in aside},
                             **{s: f"{', '.join(lost[s])}: {why[s]['statement']}" for s in self.explained if s in lost}},
               "counts": {"sentences": len(self.body), "reference_sentences": len(self.inv["references"]),
                          "numbers": n_all, "numbers_in_facts": n_all - n_open - n_aside - n_no,
                          "numbers_not_facts": n_aside + n_no, "numbers_not_captured": n_open,
                          "facts": len(out), "types": {t: sum(f["type"] == t for f in out) for t in TYPES.values()},
                          "cited": sum(f["cited"] for f in out), "table_facts": sum("table" in f for f in out),
                          "series": sum("figure" in f for f in out), "picture_facts": len(self.pictures), "points": sum(len(f.get("points", ())) for f in out),
                          "with_problem": sum("problem" in f for f in out), "copied_words": still, "checker_flagged": self.flagged,
                          "dropped": self.dropped, "thin_sentences": self.thin, "from_thin": self.filled, "found_missing": self.missing, "cited_again": sum("cited_by" in f for f in out), "disputed": sum(str(f.get("check", "")).startswith("disputed") for f in out),
                          "second_reading": self.second_reading},
               "failed_calls": self.failed, "calls": self.calls, "tokens": tokens(self.calls)}
        (self.work / "record.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
        return rec


def tokens(calls: list[dict]) -> dict:
    out: dict = {}
    for c in calls:
        m = out.setdefault(c.get("model") or "?", {"calls": 0, "prompt": 0, "cached": 0, "cache_written": 0, "completion": 0})
        m["calls"] += 1
        for k in ("prompt", "cached", "cache_written", "completion"):
            m[k] += c.get(k) or 0
    return out


# ------------------------------------------------------------------------------------------------ the record as a text
def _g(v) -> str:
    return f"{v:.7g}" if isinstance(v, float) else str(v)


def worded(f: dict) -> bool:
    """A table cell that prints more than one number ("CH4 (47%), C2H4 (13%)"): no single value a column can hold."""
    v = str(f.get("value") or "")
    return bool(re.search(r"\d", v)) and not re.fullmatch(r"[~<>≥≤ ]*[-−+]?\d[\d.,\u2009]*(?:\s*(?:±|–|-)\s*\d[\d.,]*)?\s*[%a-zµ°]{0,4}", v.strip())


def text_sha256(folder: Path) -> str:
    """The digest of a curation folder's page texts: which reading of the source, its supporting files included, a
    record was made from."""
    return hashlib.sha256("\n".join(p.read_text(encoding="utf-8") for p in sorted((Path(folder) / "work" / "texts").glob("*.txt"))).encode("utf-8")).hexdigest()


def as_text(rec: dict, per_page: int = 120, width: int = 230, drawn: bool = True) -> str:
    """The record as page texts (``[page 1]`` ...), a paragraph per fact, so that ``scale source start --text`` and any
    curation read it in place of the source. ``drawn=False`` leaves the table cells and figure points out."""
    lines = [f"{rec.get('title') or 'Untitled source'}. Facts recorded from the source."]
    lines += [f"Name: {n}." for n in rec["names"]]
    for f in rec["facts"]:
        if not drawn and ("figure" in f or "table" in f and not worded(f)):
            continue
        tag = f["type"].capitalize() + (" of a cited work" if f["cited"] else "")
        where = f.get("table") or f.get("figure") or f.get("picture") or "p. " + ", ".join(dict.fromkeys(s.split(".")[0] for s in f["sentences"]))
        ctx = (f"; {f['context']}" if f["context"] else "") + (f"; doubtful: {f['problem']}" if f.get("problem") and "copied" not in f["problem"] else "")
        if f.get("points"):
            head = f"{tag}: {f['subject']}: {f['statement']} ({f['unit'] or '1'}) against {f['x']} ({f['x_unit'] or '1'}){ctx} [{where}]:"
            run = head
            for x, y in f["points"]:
                p = f" {_g(y)} at {_g(x)};"
                if len(run) + len(p) > width and run != head:
                    lines.append(run)
                    run = f"{f['subject'][:60]}, {f['statement'][:60]} ({f['unit'] or '1'}), continued [{where}]:"
                run += p
            lines.append(run)
        else:
            val = f" = {f['value']} {f['unit'] or ''}".rstrip() if f["value"] else ""
            lines.append(f"{tag}: {f['subject']}: {f['statement']}{val}{ctx} [{where}].")
    pages = [lines[i:i + per_page] for i in range(0, len(lines), per_page)]
    return "\n".join(f"[page {n}]\n" + "\n\n".join(p) + "\n" for n, p in enumerate(pages, 1))


def as_folder(rec: dict, out: Path, repo: Path | None = None) -> Path:
    """A curation folder made from the record alone (``scale source start --text``), its table cells and figure points
    given as the document map gives a paper's, so that a curation's TABLE and SERIES lines work without the paper."""
    from . import curate
    out = Path(out)
    text = out.parent / f"{out.name}.facts.txt"
    text.parent.mkdir(parents=True, exist_ok=True)
    text.write_text(as_text(rec, drawn=False), encoding="utf-8")
    curate.start(out, text=text, repo=repo)
    tables: dict[str, dict] = {}
    figures: dict[str, dict] = {}
    for f in rec["facts"]:
        if "table" in f:
            key, i, j = f["table"].rsplit(":", 2)
            t = tables.setdefault(key, {"page": f["page"], "head": {}, "rows": {}, "context": {}})
            ref = f"ref {f['ref']}" if f.get("ref") else "".join(re.findall(r"(?:^|; )(ref .+)$", f["context"] or "")) if f["cited"] else ""
            about = (f["context"] or "").removesuffix(ref).rstrip("; ")
            if f.get("problem"):
                t.setdefault("doubt", []).append(f"row {i}, {f['statement']}: {f['problem']}")
            if about:
                t["context"].setdefault(int(j), about)
            t["head"][int(j)] = f["statement"] + (f" ({f['unit']})" if f["unit"] else "")
            t["rows"].setdefault(int(i), {"subject": f["subject"] + (f" (cited work{', ' + ref if ref else ''})" if f["cited"] else "")})[int(j)] = f["value"]
        elif "figure" in f:
            panel, _, sid = f["figure"].partition(":")
            m = re.match(r"([A-Za-z]+S?\d+(?:@S?\d+)?)((?:[a-z]\d*)?)$", panel)
            fig = figures.setdefault(m.group(1) if m else panel, {"page": f["page"], "panels": {}})
            pan = fig["panels"].setdefault(m.group(2) if m else "", {"axes": {}, "series": [], "region": f.get("region")})
            unit = f" ({f['unit']})" if f["unit"] else ""
            pan["axes"] = {"x": f"{f['x']} ({f['x_unit'] or '1'})", "y": f["statement"] + unit}
            pan["series"].append({"id": sid, "kind": "markers", "colour": None,
                                  "legend": "; ".join(x for x in (f["subject"], f["statement"] + unit, f["context"]) if x),
                                  "markers": [{"id": f"{sid}.m{n}", "x": x, "y": y, "u_x": None, "u_y": None}
                                              for n, (x, y) in enumerate(f["points"], 1)]})
    (out / "work" / "tables").mkdir(parents=True, exist_ok=True)
    (out / "work" / "figures").mkdir(parents=True, exist_ok=True)
    m: dict = {"figures": [], "tables": [], "pdfs": [], "not_mapped": []}
    for key, t in tables.items():
        js = sorted(t["head"])
        rows = [["Sample", *(t["head"][j] for j in js)]] + [[row["subject"], *(row.get(j, "") for j in js)]
                                                            for _, row in sorted(t["rows"].items())]
        tsv = f"work/tables/{key}.tsv"
        (out / tsv).write_text("\n".join("\t".join(re.sub(r"\s+", " ", c) for c in x) for x in rows) + "\n", encoding="utf-8")
        m["tables"].append({"key": key, "id": key, "label": f"Table {key[3:]}", "caption": "; ".join(
                                ["cells kept in the fact record", *(f"{t['head'][j]}: {c}" for j, c in sorted(t["context"].items())), *t.get("doubt", ())]),
                            "page": t["page"], "caption_page": t["page"], "mapped": True,
                            "segments": [{"tsv": tsv, "page": t["page"], "rows": len(rows)}]})
    for key, g in figures.items():
        given = f"work/figures/given_{key}.json"
        head = {"key": key, "label": f"Figure {key[3:]}", "caption": "points kept in the fact record", "page": g["page"]}
        panels = []
        for letter, pan in sorted(g["panels"].items()):
            region = pan["region"] or [0, 0, 1, 1]
            panels.append({"panel": letter, "region": region, "read": {
                "raster": True, "region": region, "axes": pan["axes"], "series": pan["series"], "unconfirmed": [], "ambiguous": [],
                "evidence": {"kind": "figure", "reading": "vision", "region": region,
                             "note": "points kept in the fact record of the source"}}})
        (out / given).write_text(json.dumps({**head, "panels": panels}, ensure_ascii=False), encoding="utf-8")
        m["figures"].append({**head, "id": key, "given": given})
    (out / "work" / "doc_map.json").write_text(json.dumps(m, indent=1, ensure_ascii=False), encoding="utf-8")
    return out


def claude_client(model: str, effort: str | None = None, max_tokens: int = 64000, client=None, think: bool = True) -> Model:
    """Claude through the Messages API: streamed, the source (the system prompt) cached between calls, the tokens of
    the last call in ``call.last.usage``. The credentials are the client library's own (``ANTHROPIC_API_KEY``)."""
    if client is None:
        import anthropic
        client = anthropic.Anthropic()

    def call(messages: list[dict]) -> str:
        call.last.usage = None
        system = [{"type": "text", "text": m["content"], "cache_control": {"type": "ephemeral"}}
                  for m in messages if m["role"] == "system"]
        kw: dict = {"model": model, "max_tokens": max_tokens,
                    "messages": [m for m in messages if m["role"] != "system"], **({"system": system} if system else {})}
        if effort:
            kw["output_config"] = {"effort": effort}
        if not think and "haiku" in model:               # the larger current models always think
            kw["thinking"] = {"type": "disabled"}
        if model.startswith(("claude-opus-5", "claude-fable-5", "claude-sonnet-5-5", "claude-sonnet-5-6")):
            # a declined request runs on the provider's fallback model within the same call
            stream = client.beta.messages.stream(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kw)
        else:
            stream = client.messages.stream(**kw)
        with stream as s:
            r = s.get_final_message()
        u = r.usage
        read, wrote = u.cache_read_input_tokens or 0, u.cache_creation_input_tokens or 0
        call.last.usage = {"model": model, "prompt": u.input_tokens + read + wrote, "cached": read,
                           "cache_written": wrote, "completion": u.output_tokens}
        text = "".join(b.text for b in r.content if b.type == "text")
        cut = r.stop_reason in ("max_tokens", "model_context_window_exceeded")
        if cut and text.strip():
            from .curate_lines import CutAnswer
            raise CutAnswer(f"{model} gave no whole answer (stop_reason {r.stop_reason})", text)
        if cut or r.stop_reason == "refusal" or not text.strip():
            raise RuntimeError(f"{model} gave no whole answer (stop_reason {r.stop_reason})")
        return text
    call.last, call.model = threading.local(), model    # the token use of this thread's last call
    return call


def client(base_url: str | None, model: str, key: str | None, extra: dict, effort: str | None = None) -> Model:
    if base_url:
        from .curate_lines import chat_client
        return chat_client(base_url, model, key, extra=extra, whole=True)
    return claude_client(model, effort)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m scale.factrecord", description=__doc__.split("\n\n")[0])
    ap.add_argument("action", choices=["run", "text", "folder"])
    ap.add_argument("folder", type=Path)
    ap.add_argument("--model", help="a Claude model id, or the endpoint's model id with --base-url")
    ap.add_argument("--checker-model", help="another model for the claims' second reading and the check (default: --model)")
    ap.add_argument("--base-url", help="an OpenAI-compatible endpoint (.../v1) instead of the Messages API")
    ap.add_argument("--key-env", help="the environment variable holding the endpoint's key")
    ap.add_argument("--extra", default="{}", help="JSON fields for the model's requests")
    ap.add_argument("--checker-extra", default="{}", help="JSON fields for the checker's requests")
    ap.add_argument("--second-claims", action="store_true", help="also list the claims a second time and add those missing")
    ap.add_argument("--figure-model", help="a vision-capable model that reads the panels no drawing gives (same endpoint)")
    ap.add_argument("--figure-proof-model", help="a closer vision model that proof-reads each plotted panel (same endpoint)")
    ap.add_argument("--proof-extra", help="JSON fields for the proof-reading model's requests (default: --figure-extra)")
    ap.add_argument("--proof-si", action="store_true", help="proof-read the supporting information's panels too, not the article's only")
    ap.add_argument("--figure-extra", default="{}", help="JSON fields for the figure model's requests")
    ap.add_argument("--looks", type=int, default=2, help="how often an image is read for what it shows besides plotted points (default 2)")
    ap.add_argument("--measure", choices=("auto", "yes", "no"), default="auto", help="move the points read to where the page image "
                    "shows them (auto: not for a Claude reader, whose own reading is closer)")
    ap.add_argument("--images", choices=("key", "all", "none"), default="key", help="the original pictures kept beside the record: "
                    "only those facts cannot stand for (micrographs, photographs, maps, what was not read or settled), all, or none")
    ap.add_argument("--effort", default="low", help="a Claude model's effort (no --base-url)")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--gap-parts", type=int, default=3)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    if a.action == "text":
        text = as_text(json.loads((a.folder / "work" / "facts" / "record.json").read_text(encoding="utf-8")))
        a.out.write_text(text, encoding="utf-8") if a.out else print(text)
        return 0
    if a.action == "folder":
        if not a.out:
            ap.error("folder needs --out")
        print(as_folder(json.loads((a.folder / "work" / "facts" / "record.json").read_text(encoding="utf-8")), a.out))
        return 0
    if not a.model:
        ap.error("run needs --model")
    key = os.environ.get(a.key_env) if a.key_env else None
    model = client(a.base_url, a.model, key, json.loads(a.extra), a.effort)
    checker = client(a.base_url, a.checker_model, key, json.loads(a.checker_extra), a.effort) if a.checker_model else None
    reader = client(a.base_url, a.figure_model, key, json.loads(a.figure_extra), a.effort) if a.figure_model else None
    recorder = Recorder(a.folder, model, checker, a.workers, gap_parts=a.gap_parts, figure_reader=reader,
                        openai=bool(a.base_url), second_claims=a.second_claims,
                        measure=a.measure == "yes" or a.measure == "auto" and bool(a.base_url), looks=a.looks,
                        proof=client(a.base_url, a.figure_proof_model, key, json.loads(a.proof_extra or a.figure_extra), a.effort)
                        if a.figure_proof_model else None, proof_si=a.proof_si, images=a.images)
    rec = recorder.run()
    print(json.dumps({"complete": rec["complete"], "counts": rec["counts"], "tokens": rec["tokens"], "failed_calls": rec["failed_calls"]}, indent=1))
    return 0 if rec["facts"] and rec["complete"] else 1  # the record is written all the same; a next run tries again


if __name__ == "__main__":
    sys.exit(main())
