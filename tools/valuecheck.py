"""Value-to-evidence checks: is every reported number backed by its own record's evidence?

The verbatim check (``scale graph validate --source-text``) proves that each quote is in the source. It does not
prove that a number the curator recorded is the number the quote prints: a model that misreads a table cell, shifts a
row or copies the wrong column writes a valid record with a genuine quote and a wrong value. This module closes that
gap for every value object (``{status: present, value, unit, as_reported?}``) at any depth of a record's properties:

- ``value_vs_as_reported``: the recorded ``value`` is one of the readings of the printed ``as_reported`` text;
- ``value_vs_evidence``: the value (or its ``as_reported`` text) is printed in at least one quote or page-image
  transcription of the evidence that states it: the items its ``evidence_ids`` name when it names them, else its own
  evidence, else its record's. A ``kind: figure`` transcription is the curator's reading of a plot, not printed text:
  it never backs a value, which then goes to a person as read from a figure. Signs count: ``-0.5`` is not backed by
  a printed ``0.5`` (a minus between two numbers, as in ``10-20``, is a range, not a sign).

Each value gets one outcome: ``ok``; ``flag`` (a check failed: a person must look); or ``unverifiable`` (the number
is written in words, its quotes are withheld under the copyright cap, or the record cites no text), which a person
also checks when the review sheet lists it. The checks never change a record. They are deterministic and read only
the document, so CI and an agent get the same answer (``scale review values``).

These outcomes are machine validation only: a value and its quote copied together from the wrong table column pass
them. Scientific review is a separate, human step (``scientific_review`` below): a value is ``reviewed`` only when a
person's check file records the original's row, column and comparison basis and the value they read there, and it
equals the recorded value. No tool reads the original; a machine ``ok`` only makes a value eligible for that check.
"""

from __future__ import annotations

import fnmatch
import json
import math
import re
from pathlib import Path
from typing import Any, Iterator

from .sourcetext import numbers_in, values_in

_REL_TOL = 1e-6
_FIGURE = re.compile(r"\b(?:fig(?:ure)?s?\.?\s*\d|plotted|curve|abscissa|ordinate|read from (?:the )?(?:plot|graph))",
                     re.IGNORECASE)


def _close(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=_REL_TOL, abs_tol=1e-12)


_UNITS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                         "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * i for i, w in enumerate("_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()) if i > 1}
_SCALES = {"hundred": 100, "thousand": 1000}


def _word_numbers(text: str) -> list[float]:
    """Numbers written in words ("two parts", "Two hundred and fifty", "forty-five"), as print often has them."""
    out, cur, total, seen = [], 0, 0, False
    for w in re.findall(r"[a-z]+", (text or "").casefold()) + ["."]:
        if w in _UNITS or w in _TENS:
            cur += _UNITS.get(w, 0) + _TENS.get(w, 0); seen = True
        elif w in _SCALES and seen:
            total += (cur or 1) * _SCALES[w] if w == "thousand" else 0
            cur = cur * 100 if w == "hundred" else 0; seen = True
        elif w == "and" and seen:
            continue
        else:
            if seen:
                out.append(float(total + cur))
            cur, total, seen = 0, 0, False
    return out


# a minus that makes a number negative: at the start or after a space, "=", "(", "[", ",", ":", ";", "~", "≈", "<",
# ">" or "/", never between two numbers or after a letter (a range "10-20", a name "Cu-HCl(323)"); an em dash, which
# OCR of old print gives for a minus, only at the start or after a space
_NEGATIVE = re.compile(r"(?:(?:^|(?<=[\s=(\[,:;~≈<>/]))[-−–‑]|(?:^|(?<=\s))—)\s?(?=\.?\d)")
_NUMBER_RUN = re.compile(r"[\d.,]*\d(?:\s*[×x]\s*10\s*[⁻\-−]?[⁰¹²³⁴⁵⁶⁷⁸⁹\d]+)?")


def _magnitudes(t: str) -> list[float]:
    grouped = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", t)            # 125,000,000: thousands separators
    out = values_in(t) + values_in(grouped) + [float(n) for n in numbers_in(t, lenient=True)] + _word_numbers(t)
    return [abs(x) for x in out]


def readings(text: str) -> list[float]:
    """Every number a printed text can stand for, with its sign: the readings of values_in, OCR look-alikes inside
    digit runs ("39O" for 390, "3, 560" for 3560), and numbers in words; a number after a minus sign (``_NEGATIVE``)
    is read negative."""
    t, negative, rest, at = text or "", [], [], 0
    for m in _NEGATIVE.finditer(t):
        run = _NUMBER_RUN.match(t, m.end())
        if not run:
            continue
        rest.append(t[at:m.start()])
        negative.append(run.group())
        at = run.end()
    rest.append(t[at:])
    return _magnitudes(" ".join(rest)) + [-x for n in negative for x in _magnitudes(n)]


def _norm(text: str) -> str:
    """Whitespace collapsed, line-break hyphens joined, case folded: the form quotes are compared in."""
    t = re.sub(r"(\w)-\s+(\w)", r"\1\2", text or "")
    return re.sub(r"\s+", " ", t).strip().casefold()


def _is_value(v: Any) -> bool:
    return isinstance(v, dict) and v.get("status") == "present" and isinstance(v.get("value"), (int, float)) \
        and not isinstance(v.get("value"), bool)


def iter_values(props: dict, path: str = "") -> Iterator[tuple[str, dict]]:
    """Every present numeric value object in a record's properties, with its path (``conversion``,
    ``conditions[2].temperature``). Evidence items are not walked."""
    for k, v in (props or {}).items():
        if k == "evidence":
            continue
        p = f"{path}.{k}" if path else k
        if _is_value(v):
            yield p, v
        elif isinstance(v, dict):
            yield from iter_values(v, p)
        elif isinstance(v, list):
            for i, x in enumerate(v):
                if _is_value(x):
                    yield f"{p}[{i}]", x
                elif isinstance(x, dict):
                    yield from iter_values(x, f"{p}[{i}]")


def cited(value: dict, evidence: list) -> list[dict]:
    """The evidence items that state a value: those its ``evidence_ids`` name (when they name items of the record),
    else its own evidence, else its record's."""
    items = [e for e in evidence or [] if isinstance(e, dict)]
    ids = value.get("evidence_ids")
    if isinstance(ids, list) and ids:
        named = [e for e in items if e.get("id") in ids]
        if named:
            return named
    return [e for e in (value.get("evidence") or items) if isinstance(e, dict)]


def _texts(evidence: list) -> tuple[list[str], int]:
    """The printed texts the evidence cites (quotes, and page-image transcriptions of anything but a figure) and how
    many items have their text withheld."""
    texts, withheld = [], 0
    for ev in evidence or []:
        if not isinstance(ev, dict):
            continue
        got = [t for t in (ev.get("quote"), None if ev.get("kind") == "figure" else ev.get("transcription")) if t]
        texts += got
        if not got and "withheld" in (ev.get("note") or ""):
            withheld += 1
    return texts, withheld


def check_value(value: dict, evidence: list) -> dict:
    """The outcome for one value object against the evidence of its record (or its own, when it carries some)."""
    ev = cited(value, evidence)
    texts, withheld = _texts(ev)
    x = float(value["value"])
    rep = value.get("as_reported")
    problems, notes = [], []

    printed = readings(" | ".join(texts))          # what the source prints; as_reported is the curator's copy of it
    from_figure = bool(_FIGURE.search(rep or "")) and not any(_close(x, r) for r in readings(rep or "")) or \
        any(e.get("kind") == "figure" for e in ev) and not any(_close(x, r) for r in printed)
    if from_figure:      # a value read off a plot: no text prints it, a person checks it against the figure
        return {"outcome": "unverifiable", "checks_failed": [], "problems": [],
                "notes": ["read from a figure: check against the plot"]}

    if isinstance(rep, str) and rep.strip():
        got = readings(rep)
        if not got:
            notes.append("as_reported prints no number")
        elif not any(_close(x, r) for r in got):
            problems.append(("value_vs_as_reported", f"value {value['value']} is not a reading of as_reported {rep!r}"))

    if texts:
        joined = " | ".join(texts)
        in_text = any(_close(x, r) for r in printed)
        rep_in_text = isinstance(rep, str) and rep.strip() and _norm(rep) in _norm(joined) \
            and any(_close(x, r) for r in readings(rep) or [x])
        if not (in_text or rep_in_text):
            problems.append(("value_vs_evidence", "neither the value nor its as_reported text is printed in the quotes "
                                                  "this record cites (cite the passage that states it)"))
    elif withheld:
        notes.append("quotes withheld under the copyright cap: check against the source")
    else:
        notes.append("the record cites no quoted text")

    outcome = "flag" if problems else ("unverifiable" if notes else "ok")
    return {"outcome": outcome, "checks_failed": [c for c, _ in problems], "problems": [m for _, m in problems],
            "notes": notes}


def check_document(doc: dict) -> dict:
    """Every numeric value of a scale-catal document checked against its record's evidence."""
    rows = []
    for kind, recs in (("node", doc.get("nodes") or []), ("link", doc.get("links") or [])):
        for r in recs:
            props = r.get("props") or {}
            for path, v in iter_values(props):
                res = check_value(v, props.get("evidence") or [])
                ev = cited(v, props.get("evidence") or [])     # the item that prints it, else the first it cites
                first = next((e for e in ev if any(_close(float(v["value"]), r) for r in readings(" ".join(
                    _texts([e])[0])))), ev[0] if ev else {})
                rows.append({"record": r["id"], "kind": kind, "label": r.get("label") or r.get("type"),
                             "name": props.get("name"), "path": path, "value": v.get("value"),
                             "unit": v.get("unit"), "as_reported": v.get("as_reported"), "bound": v.get("bound"),
                             "locator": first.get("locator"), "quote": first.get("quote"), **res})
    counts = {k: sum(r["outcome"] == k for r in rows) for k in ("ok", "flag", "unverifiable")}
    failed = {c: sum(c in r["checks_failed"] for r in rows) for c in ("value_vs_as_reported", "value_vs_evidence")}
    return {"values": len(rows), "counts": counts, "checks_failed": failed, "rows": rows}


def _cell(x: Any, n: int = 90) -> str:
    s = "" if x is None else str(x)
    s = s.replace("|", "\\|").replace("\n", " ")
    return s if len(s) <= n else s[: n - 1] + "…"


def review_sheet(result: dict, title: str = "Value review sheet", all_values: bool = True) -> str:
    """A markdown sheet for the person who reviews a curation: flagged values first, then those no tool can
    verify, then (optionally) every other value, each beside the text it rests on."""
    c = result["counts"]
    out = [f"# {title}", "",
           f"{result['values']} numeric values: **{c['flag']} flagged**, {c['unverifiable']} unverifiable by tools, "
           f"{c['ok']} backed by their quotes.", "",
           "Check every flagged and unverifiable value against the source (page, table, figure). Tick a row when the "
           "recorded value, unit and bound match what the source prints.", ""]
    order = [("flag", "Flagged: the recorded number is not backed by its quote"),
             ("unverifiable", "Unverifiable by tools: check by hand")] + ([("ok", "Backed by their quotes")]
                                                                          if all_values else [])
    for key, heading in order:
        rows = sorted((r for r in result["rows"] if r["outcome"] == key),     # alike problems together, to clear at once
                      key=lambda r: (r["checks_failed"] != ["value_vs_as_reported"], str(r["as_reported"]), r["record"]))
        if not rows:
            continue
        out += [f"## {heading} ({len(rows)})", "",
                "| ✓ | record | property | value | as reported | locator | quote | why |",
                "|---|---|---|---|---|---|---|---|"]
        for r in rows:
            val = f"{'≤ ' if r['bound'] == 'upper' else '≥ ' if r['bound'] == 'lower' else ''}{r['value']} {r['unit'] or ''}"
            why = "; ".join(r["problems"] + r["notes"])
            out.append(f"| ☐ | {_cell(r['name'] or r['record'], 50)} | {r['path']} | {_cell(val, 30)} | "
                       f"{_cell(r['as_reported'], 40)} | {_cell(r['locator'], 20)} | {_cell(r['quote'])} | {_cell(why, 80)} |")
        out.append("")
    return "\n".join(out)


# --- scientific review: a person's independent check of key values against the original ----------------------------

CHECK_FIELDS = ("reviewer", "checked_on", "row", "column", "basis", "read_value")
_AGENT = re.compile(r"claude|agent|\bbot\b|\[bot\]|gpt|llm|assistant|\bai\b|copilot|gemini", re.IGNORECASE)


def load_checks(path: str | Path) -> list[dict]:
    """The reviewer's check entries from a JSON or YAML file: a list, or an object with a ``checks`` list."""
    text = Path(path).read_text(encoding="utf-8")
    data = json.loads(text) if str(path).endswith(".json") else __import__("yaml").safe_load(text)
    items = data.get("checks") if isinstance(data, dict) else data
    if not isinstance(items, list) or not all(isinstance(e, dict) for e in items):
        raise ValueError("a checks file is a list of entries (or an object with a 'checks' list of entries)")
    return items


def _blank(x: Any) -> bool:
    return x is None or (isinstance(x, str) and not x.strip())


def _read_number(x: Any) -> float | None:
    if isinstance(x, bool):
        return None
    if isinstance(x, (int, float)):
        return float(x)
    try:
        return float(str(x).strip().replace("−", "-"))
    except ValueError:
        return None


def _judge(row: dict, entries: list[dict]) -> tuple[str, str]:
    if row["outcome"] == "flag":
        return "held", "machine validation flagged this value: fix the record first (" + "; ".join(row["problems"]) + ")"
    if not entries:
        return "held", "no independent check: a reviewer reads the original's row, column and basis and records them"
    if len(entries) > 1:
        return "held", f"{len(entries)} check entries for this value: keep one"
    e = entries[0]
    missing = [f for f in CHECK_FIELDS if _blank(e.get(f))]
    if missing:
        return "held", "check incomplete: " + ", ".join(missing) + " empty"
    if _AGENT.search(str(e["reviewer"])):
        return "held", f"reviewer {e['reviewer']!r} is not a person: an agent never counts as the reviewer"
    got = _read_number(e["read_value"])
    if got is None:
        return "held", f"read_value {e['read_value']!r} is not a single number"
    diffs = []
    if not _close(got, float(row["value"])):
        diffs.append(f"the reviewer read {e['read_value']} in the original (row {e['row']!r}, column {e['column']!r}, "
                     f"basis {e['basis']!r}); the record has {row['value']}")
    if not _blank(e.get("unit")) and not _blank(row["unit"]) and str(e["unit"]).strip() != str(row["unit"]).strip():
        diffs.append(f"the reviewer read unit {e['unit']!r}; the record has {row['unit']!r}")
    if diffs:
        return "rejected", "; ".join(diffs)
    return "reviewed", f"{e['reviewer']} on {e['checked_on']}: row {e['row']!r}, column {e['column']!r}, basis {e['basis']!r}"


def scientific_review(result: dict, checks: list[dict] | None = None, key: list[str] | None = None) -> dict:
    """Scientific-review status of the key values (every value, or those whose path matches a ``key`` pattern such
    as ``results.*``): ``reviewed`` (a person's complete check agrees with the record), ``rejected`` (it disagrees)
    or ``held`` (no check, an incomplete one, or the machine flagged the value). ``ok`` is never ``reviewed``."""
    by: dict[tuple, list[dict]] = {}
    for e in checks or []:
        by.setdefault((e.get("record"), e.get("path")), []).append(e)
    rows, used = [], set()
    for r in result["rows"]:
        if key and not any(fnmatch.fnmatchcase(r["path"], k) for k in key):
            continue
        k = (r["record"], r["path"])
        used.add(k)
        status, why = _judge(r, by.get(k, []))
        rows.append({"record": r["record"], "name": r["name"], "path": r["path"], "value": r["value"], "unit": r["unit"],
                     "machine_validation": r["outcome"], "scientific_review": status, "why": why})
    counts = {s: sum(x["scientific_review"] == s for x in rows) for s in ("reviewed", "held", "rejected")}
    return {"key_values": len(rows), "counts": counts, "rows": rows,
            "unmatched_checks": [{"record": a, "path": b} for (a, b) in by if (a, b) not in used]}


def checks_template(sci: dict) -> dict:
    """A check file with one blank entry per key value, for the reviewer to fill in (never filled by a tool)."""
    return {"checks": [{"record": r["record"], "path": r["path"], "recorded_value": r["value"], "unit": r["unit"],
                        "reviewer": "", "checked_on": "", "row": "", "column": "", "basis": "", "read_value": "",
                        "note": ""} for r in sci["rows"]]}


def scientific_sheet(sci: dict) -> str:
    """Markdown for the scientific-review part of the sheet: what the reviewer fills in for every key value."""
    c = sci["counts"]
    out = ["# Scientific review (separate from machine validation)", "",
           "Machine validation checks a value against the quotes of its own record only. A machine `ok` makes a value "
           "**eligible** for review, never reviewed. Open the original, find the value yourself, and record its row, "
           "column and comparison basis (model, variant, condition) and the number you read, in the checks file "
           "(`scale review values --template`).", "",
           f"{sci['key_values']} key values: **{c['reviewed']} reviewed**, {c['held']} held, {c['rejected']} rejected.", "",
           "| record | property | recorded | machine validation | scientific review | row | column | basis | read value |",
           "|---|---|---|---|---|---|---|---|---|"]
    order = {"rejected": 0, "held": 1, "reviewed": 2}
    for r in sorted(sci["rows"], key=lambda r: (order[r["scientific_review"]], r["record"], r["path"])):
        fill = "" if r["scientific_review"] == "reviewed" else "_to fill in_"
        rec = f"{r['value']} {r['unit'] or ''}"
        out.append(f"| {_cell(r['name'] or r['record'], 40)} | {r['path']} | {_cell(rec, 20)} | "
                   f"{r['machine_validation']} | **{r['scientific_review']}**: {_cell(r['why'], 110)} | {fill} | {fill} | {fill} | {fill} |")
    for u in sci["unmatched_checks"]:
        out.append(f"\nCheck entry matches no key value: {u['record']} {u['path']}")
    return "\n".join(out) + "\n"
