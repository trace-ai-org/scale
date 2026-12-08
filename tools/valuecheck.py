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

Five more flags point at slips the two checks above let through or report without saying what is wrong
(:data:`CHECKS` names them, :data:`REASONS` gives the line the review sheet prints for each):

- ``exponent_vs_printed``: the value has the mantissa of a printed power of ten (``4.95 × 10⁻⁵``, ``4.95E-5``) but
  not its whole signed exponent (recorded 4.95e5, or 4.95 with the exponent lost);
- ``range_vs_printed``: a range (``lower``, ``upper``) whose bounds or signs differ from the range its text prints
  (``−20 to −10 °C`` recorded as −10..20 or 10..20);
- ``range_is_composition``: a range whose printed pair reads as the two parts of a composition (``Ar/CO2 92–8 %
  v/v``, ``H2:N2 = 3:1``, ``80/20 wt%``), not as a span of values;
- ``unit_basis_differs`` (across the document): values of one property whose units differ only by a normalization
  basis (``mol g_cat⁻¹ h⁻¹`` and ``mol g_metal⁻¹ h⁻¹``, ``mA cm⁻²_geo`` and ``mA cm⁻²_ECSA``), which may be an
  inconsistency of the curation or two bases the source does report;
- ``potential_sign_outlier`` (across the document): a catalytic test's electrode potential whose sign is the
  minority among the tests' potentials on the same scale, while the same magnitude is printed with the other sign
  elsewhere in the document; a source may have both, so a person checks the sign against it.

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
import unicodedata
from pathlib import Path
from typing import Any, Iterator

from .sourcetext import _SUPER, numbers_in, values_in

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
_NUMBER_RUN = re.compile(r"[\d.,]*\d(?:\s*[×x]\s*10\s*[⁻\-−]?[⁰¹²³⁴⁵⁶⁷⁸⁹\d]+|[eE][-−+]?\d{1,3}(?!\w))?")


CHECKS = ("value_vs_as_reported", "value_vs_evidence", "exponent_vs_printed", "range_vs_printed",
          "range_is_composition", "unit_basis_differs", "potential_sign_outlier")
REASONS = {
    "value_vs_as_reported": "the recorded number is not a reading of its own as_reported text",
    "value_vs_evidence": "neither the number nor its as_reported text is printed in the quotes its record cites",
    "exponent_vs_printed": "the number has the mantissa of a printed power of ten but not its whole signed exponent",
    "range_vs_printed": "the range's bounds or signs differ from the range its text prints",
    "range_is_composition": "the printed pair reads as a two-part composition (a mixture, a ratio), not a range",
    "unit_basis_differs": "other values of this property have a unit that differs only by its normalization basis",
    "potential_sign_outlier": "the electrode potential's sign is the minority among the tests and the other sign "
                              "is printed elsewhere: check the sign against the source",
}

# a printed power of ten with its mantissa: 4.95 × 10⁻⁵, 4.95 x 10^-12, 4.95·10(−5), 4,46 .10-5, 4.95E-5
_POWER = re.compile(r"(?<![\w.,])([-−–‑]?)\s?(\d+(?:[.,]\d+)?)\s*(?:(?:[×xX*·]|\s?\.)\s*10\s*\^?\s*\(?\s*([-−–‑+]?)\s*"
                    r"(\d{1,3})\s*\)?|[eE]([-−–+]?)(\d{1,3}))(?![\d.])")


def powers_of_ten(text: str) -> list[tuple[float, float, str]]:
    """Each printed power of ten with a mantissa, as (signed mantissa, whole signed value, printed text)."""
    out = []
    for m in _POWER.finditer((text or "").translate(_SUPER)):
        mant = float(m.group(2).replace(",", ".")) * (-1 if m.group(1) else 1)
        sign, digits = (m.group(3), m.group(4)) if m.group(4) else (m.group(5), m.group(6))
        exp = int(digits) * (-1 if sign and sign != "+" else 1)
        out.append((mant, mant * 10.0 ** exp, m.group(0).strip()))
    return out


def _magnitudes(t: str) -> list[float]:
    grouped = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", t)            # 125,000,000: thousands separators
    out = values_in(t) + values_in(grouped) + [float(n) for n in numbers_in(t, lenient=True)] + _word_numbers(t)
    out += [v for _, v, _ in powers_of_ten(t)]                  # 4.95E-5, 3.1 × 10^(−12)
    return [abs(x) for x in out]


def readings(text: str) -> list[float]:
    """Every number a printed text can stand for, with its sign: the readings of values_in, OCR look-alikes inside
    digit runs ("39O" for 390, "3, 560" for 3560), numbers in words, and each power of ten with its mantissa as a
    whole (``4.95E-5``, ``3.1 × 10^(−12)``); a number after a minus sign (``_NEGATIVE``) is read negative."""
    t, negative, rest, at = text or "", [], [], 0
    for m in _NEGATIVE.finditer(t):
        run = _NUMBER_RUN.match(t, m.end())
        if not run:
            continue
        rest.append(t[at:m.start()])
        negative.append(run.group())
        at = run.end()
    rest.append(t[at:])
    powers = [v for _, v, _ in powers_of_ten(t)]
    return _magnitudes(" ".join(rest)) + [-x for n in negative for x in _magnitudes(n)] + powers


def _norm(text: str) -> str:
    """Whitespace collapsed, line-break hyphens joined, case folded: the form quotes are compared in."""
    t = re.sub(r"(\w)-\s+(\w)", r"\1\2", text or "")
    return re.sub(r"\s+", " ", t).strip().casefold()


def _number(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _is_range(v: Any) -> bool:
    return isinstance(v, dict) and v.get("status") == "present" and _number(v.get("lower")) and _number(v.get("upper"))


def _is_value(v: Any) -> bool:
    """A present value object with a number: a ``value``, or a range's ``lower`` and ``upper``."""
    return isinstance(v, dict) and v.get("status") == "present" and _number(v.get("value")) or _is_range(v)


def iter_values(props: dict, path: str = "") -> Iterator[tuple[str, dict]]:
    """Every present numeric value object (a number or a range) in a record's properties, with its path
    (``conversion``, ``conditions[2].temperature``). Evidence items are not walked."""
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


# two printed numbers as a pair: a range ("−20 to −10 °C", "250–260", "between 5 and 10") or the parts of a
# composition ("92–8 % v/v", "3:1", "80/20 wt%"); a minus before a number is its sign ("−20–−10"), a dash between two
# numbers the separator ("--" too, OCR's en dash); a power of ten after the pair scales both ends ("0.5-0.6 × 10⁻²");
# a comma before three digits groups thousands ("20,000-40,000"), another is a decimal point ("1 - 1,5%"); the "10-4"
# of "5.5 x 10-4" is an exponent, not a pair
_PAIR_NUMBER = r"(\d{1,3}(?:,\d{3})+(?![\d,])|\d+(?:[.,]\d+)?)"
_PAIR = re.compile(r"(?<![\w.,*^])(?<![×*·]\s)(?<![xX]\s)(?:([-−–‑—])\s?)?" + _PAIR_NUMBER
                   + r"\s*(?:°\s?[CFK]|K|%)?\s*(to|and|--|–|—|-|−|~|…|\.\.\.?|/|:)\s*(?:([-−–‑])\s?)?" + _PAIR_NUMBER
                   + r"(?![\d.]|,-?\s?\d)(?:\s*[×xX*·]\s*10\s*\^?\s*\(?\s*([-−–‑]?)\s*(\d{1,3}))?")
_SPECIES_PAIR = re.compile(r"\b[A-Z][a-z]?[A-Za-z\d₀-₉]*\s?[/:]\s?[A-Z][a-z]?[A-Za-z\d₀-₉]*\b")
_COMPOSITION_UNIT = re.compile(r"\s*%?\s*\(?\s*(?:v/v|w/w|vol\.?\s*%|wt\.?\s*%|mol\.?\s*%|at\.?\s*%|by volume|by weight|"
                               r"by mass)", re.IGNORECASE)
_COMPOSITION_WORD = re.compile(r"\b(?:mixture|mixed|balance|ratio|composition|blend)\b", re.IGNORECASE)
_NOT_PARTS = re.compile(r"\s*(?:°|K\b|min\b|h\b|hr|s\b|V\b|mV\b|bar\b|atm\b|MPa\b|kPa\b|nm\b|mm\b|cm\b|µm\b|days?\b)")


def _pair_number(t: str) -> float:
    return float(t.replace(",", "") if re.fullmatch(r"\d{1,3}(?:,\d{3})+", t) else t.replace(",", "."))


def printed_pairs(text: str) -> list[dict]:
    """The pairs of numbers a text prints as a range or as the parts of a composition, each with its signed ends
    (``a``, ``b``), its separator and whether it reads as a composition (:func:`_reads_as_composition`)."""
    out, text = [], (text or "").translate(_SUPER)
    for m in _PAIR.finditer(text):
        scale = 10.0 ** (int(m.group(7)) * (-1 if m.group(6) else 1)) if m.group(7) else 1.0
        a = _pair_number(m.group(2)) * (-1 if m.group(1) else 1) * scale
        b = _pair_number(m.group(5)) * (-1 if m.group(4) else 1) * scale
        out.append({"a": a, "b": b, "sep": m.group(3), "printed": m.group(0).strip(),
                    "composition": _reads_as_composition(text, m, abs(a), abs(b))})
    return out


def _reads_as_composition(text: str, m: re.Match, a: float, b: float) -> bool:
    """A pair printed as a ratio ("3:1", "80/20") is a composition; one printed with a dash or "to" only when its parts
    sum to 100 and the context names one: a ratio of named species ("Ar/CO2 92–8"), a composition basis after it
    ("v/v", "wt%", "mol%"; then the larger part first, as a mixture is printed) or a word (mixture, balance, ratio).
    Ordering alone never decides it: "80–20 °C" is a cooling ramp, "25–28 wt%" a loading range."""
    if m.group(3) in ("/", ":"):
        return True
    if m.group(7) or abs(a + b - 100) > 1 or m.group(3) == "and":
        return False
    before, after = text[max(0, m.start() - 30):m.start()], text[m.end():m.end() + 30]
    if _NOT_PARTS.match(after):
        return False
    named = _SPECIES_PAIR.search(before) or _SPECIES_PAIR.match(after.lstrip(" %"))
    return bool(named or _COMPOSITION_WORD.search(before + " " + after) or (_COMPOSITION_UNIT.match(after) and a > b))


# units in which two numbers can be the parts of a composition: dimensionless, percent, a ratio, a fraction
_PARTS_UNIT = re.compile(r"^\s*(?:1|-|%.*|.*\b(?:ratio|fraction|parts?|v/v|w/w|vol|wt|mol/mol|at)\b.*)?\s*$", re.IGNORECASE)


def _check_range(value: dict, ev: list, texts: list[str], withheld: int) -> dict:
    """A range (``lower``, ``upper``) against the pairs its as_reported text and quotes print. A composition is
    considered only for a range whose unit could be a composition's (dimensionless, %, a ratio): two temperatures
    printed "370 / 550" are not the parts of a mixture."""
    lo, hi = float(value["lower"]), float(value["upper"])
    rep = value.get("as_reported") if isinstance(value.get("as_reported"), str) else ""
    problems, notes = [], []

    def same(p: dict) -> bool:
        return _close(min(p["a"], p["b"]), lo) and _close(max(p["a"], p["b"]), hi)

    def magnitudes(p: dict) -> bool:
        return _close(min(abs(p["a"]), abs(p["b"])), min(abs(lo), abs(hi))) and \
            _close(max(abs(p["a"]), abs(p["b"])), max(abs(lo), abs(hi)))

    in_rep, in_quotes = printed_pairs(rep), [p for t in texts for p in printed_pairs(t)]
    parts_unit = bool(_PARTS_UNIT.match(str(value.get("unit") or "")))
    comp = [p for p in in_rep + in_quotes if p["composition"] and magnitudes(p)] if parts_unit else []
    spans = [p for p in in_rep + in_quotes if p["sep"] not in ("/", ":") and (not p["composition"] or not parts_unit)]
    if comp:
        problems.append(("range_is_composition", f"printed {comp[0]['printed']!r} reads as the two parts of a "
                                                 f"composition, not a range from {lo:g} to {hi:g}"))
    elif not any(same(p) for p in spans):
        signs = [p for p in spans if magnitudes(p)]
        rep_read = readings(rep)
        rep_spans = [p for p in in_rep if p in spans and not all(any(_close(x, r) for r in rep_read) for x in (lo, hi))]
        if signs:
            problems.append(("range_vs_printed", f"bounds {lo:g} to {hi:g} have the magnitudes of printed "
                                                 f"{signs[0]['printed']!r} but not its signs"))
        elif rep_spans:
            problems.append(("range_vs_printed", f"bounds {lo:g} to {hi:g} are not the range as_reported prints "
                                                 f"({rep_spans[0]['printed']!r}) and not both printed in it"))
    if not problems:
        if not texts:
            notes.append("read from a figure: check against the plot" if any(e.get("kind") == "figure" for e in ev)
                         else "quotes withheld under the copyright cap: check against the source" if withheld
                         else "the record cites no quoted text")
        else:
            printed = readings(" | ".join(texts))
            if not (any(same(p) for p in in_quotes) or all(any(_close(x, r) for r in printed) for x in (lo, hi))):
                notes.append("the quotes do not print these bounds as such: check the range by hand")
    outcome = "flag" if problems else ("unverifiable" if notes else "ok")
    return {"outcome": outcome, "checks_failed": [c for c, _ in problems], "problems": [m for _, m in problems],
            "notes": notes}


def _exponent_problem(x: float, texts: list[str]) -> str | None:
    """A value with the mantissa of a printed power of ten but not its whole signed value (4.95e-5 for a printed
    "4.95 × 10^5", or 4.95 for "4.95 × 10⁻⁵"), unless the value is also printed outside every power of ten."""
    powers = [p for t in texts for p in powers_of_ten(t)]
    if not powers or any(_close(x, v) for _, v, _ in powers):
        return None
    if any(_close(x, r) for r in readings(" | ".join(_POWER.sub(" ", t.translate(_SUPER)) for t in texts))):
        return None
    for mant, v, printed in powers:
        if x and mant:
            k = math.log10(abs(x / mant))
            if abs(k - round(k)) < 1e-6:
                return f"value {x:g} has the mantissa of printed {printed!r} (= {v:g}) but not its whole signed value"
    return None


def check_value(value: dict, evidence: list) -> dict:
    """The outcome for one value object against the evidence of its record (or its own, when it carries some)."""
    ev = cited(value, evidence)
    texts, withheld = _texts(ev)
    if not _number(value.get("value")):
        return _check_range(value, ev, texts, withheld)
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

    exp = _exponent_problem(x, ([rep] if isinstance(rep, str) and rep.strip() else []) + texts)
    if exp:
        problems.append(("exponent_vs_printed", exp))

    outcome = "flag" if problems else ("unverifiable" if notes else "ok")
    return {"outcome": outcome, "checks_failed": [c for c, _ in problems], "problems": [m for _, m in problems],
            "notes": notes}


# --- checks across a document: one property's units, the tests' potentials ------------------------------------------

# a normalization basis printed in a unit: a subscript word (g_cat, mg_Pt, cm⁻²_ECSA, cm-2geo) or a word after a mass
# or an area ("kg catalyst", "g metal")
_BASIS = re.compile(r"(?:_\{?|(?<=[a-zA-Z²³\d-])|(?<=\s)|(?<=\())\(?((?i:cat(?:alyst)?|metal|geo(?:m(?:etric)?)?|ecsa|"
                    r"active|surf(?:ace)?|support)|Pt|Pd|Cu|Ni|Ru|Rh|Ir|Au|Ag|Co|Fe|Zn|Mo)\)?\}?(?=[\s^\-_/·.)\d]|$)")


def _basis_split(unit: str) -> tuple[str, frozenset]:
    """A unit without its normalization basis (compared blind to spacing and to how an exponent is printed) and the
    basis words it names."""
    u = unicodedata.normalize("NFKC", unit or "").translate(_SUPER).replace("−", "-")
    words = frozenset(w.casefold() for w in _BASIS.findall(u))
    bare = re.sub(r"[\s_^{}()·.*]", "", _BASIS.sub("", u))
    return bare, words


def _property_key(row: dict, value: dict) -> str:
    """The property a value states: its path without positions (``conditions.temperature``), with a result entry's
    variable."""
    path = re.sub(r"\[\d+\]", "", row["path"])
    var = value.get("variable")
    return f"{path}:{var}" if isinstance(var, str) and var else path


def _flag(row: dict, check: str, problem: str) -> None:
    if check not in row["checks_failed"]:
        row["checks_failed"].append(check)
        row["problems"].append(problem)
        row["outcome"] = "flag"


def _unit_basis(rows: list[dict], values: list[dict]) -> None:
    """Values of one property (on records of one label) whose units differ only by a normalization basis."""
    groups: dict[tuple, dict[str, list[dict]]] = {}
    for row, v in zip(rows, values):
        if isinstance(v.get("unit"), str) and v["unit"].strip():
            bare, _ = _basis_split(v["unit"])
            groups.setdefault((row["label"], _property_key(row, v), bare), {}).setdefault(v["unit"], []).append(row)
    for by_unit in groups.values():
        if len({_basis_split(u)[1] for u in by_unit}) < 2:
            continue
        for unit, members in by_unit.items():
            others = ", ".join(f"{u!r} ({len(m)})" for u, m in sorted(by_unit.items()) if u != unit)
            for row in members:
                _flag(row, "unit_basis_differs", f"unit {unit!r}; other values of this property are in {others}: "
                                                 "another normalization basis (both kept as recorded; check which "
                                                 "basis the source states)")


def _potential_signs(rows: list[dict], values: list[dict], scales: list, all_texts: str) -> None:
    """A catalytic test's electrode potential of the minority sign (at most a quarter of three or more on one scale)
    whose magnitude is printed with the other sign somewhere in the document."""
    groups: dict[tuple, list[tuple[dict, float]]] = {}
    for row, v, scale in zip(rows, values, scales):
        if row["label"] == "CatalyticTest" and re.sub(r"\[\d+\]", "", row["path"]).split(".")[-1] == "electrode_potential" \
                and _number(v.get("value")) and v["value"]:
            key = (_basis_split(v.get("unit") or "")[0].casefold(), v.get("potential_reference") or scale)
            groups.setdefault(key, []).append((row, float(v["value"])))
    printed = None
    for members in groups.values():
        neg = sum(x < 0 for _, x in members)
        minority = min(neg, len(members) - neg)
        if len(members) < 3 or minority == 0 or minority > 0.25 * len(members):
            continue
        printed = printed if printed is not None else readings(all_texts)
        minority_negative = neg == minority
        for row, x in members:
            if (x < 0) == minority_negative and any(_close(-x, r) for r in printed):
                _flag(row, "potential_sign_outlier",
                      f"potential {x:g} has the minority sign among {len(members)} tests' potentials on this scale, "
                      f"and {-x:g} is printed elsewhere in the document: check the sign against the source")


def check_document(doc: dict) -> dict:
    """Every numeric value of a scale-catal document checked against its record's evidence, then across the
    document (one property's units, the catalytic tests' electrode potentials)."""
    rows, values, scales, texts = [], [], [], []
    for kind, recs in (("node", doc.get("nodes") or []), ("link", doc.get("links") or [])):
        for r in recs:
            props = r.get("props") or {}
            texts += _texts(props.get("evidence") or [])[0]
            for path, v in iter_values(props):
                res = check_value(v, props.get("evidence") or [])
                ev = cited(v, props.get("evidence") or [])     # the item that prints it, else the first it cites
                x = float(v["value"] if _number(v.get("value")) else v["lower"])
                first = next((e for e in ev if any(_close(x, r) for r in readings(" ".join(
                    _texts([e])[0])))), ev[0] if ev else {})
                if isinstance(v.get("as_reported"), str):
                    texts.append(v["as_reported"])
                rows.append({"record": r["id"], "kind": kind, "label": r.get("label") or r.get("type"),
                             "name": props.get("name"), "path": path, "value": v.get("value"),
                             **({} if _number(v.get("value")) else {"lower": v["lower"], "upper": v["upper"]}),
                             "unit": v.get("unit"), "as_reported": v.get("as_reported"), "bound": v.get("bound"),
                             "locator": first.get("locator"), "quote": first.get("quote"), **res})
                values.append(v)
                scales.append(props.get("reference_scale"))
    _unit_basis(rows, values)
    _potential_signs(rows, values, scales, " | ".join(texts))
    counts = {k: sum(r["outcome"] == k for r in rows) for k in ("ok", "flag", "unverifiable")}
    failed = {c: sum(c in r["checks_failed"] for r in rows) for c in CHECKS}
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
    kinds = [c for c in CHECKS if result["checks_failed"].get(c)]
    if kinds:
        out += ["Flags on this sheet (a flag never changes a record; a person decides):", ""]
        out += [f"- `{c}` ({result['checks_failed'][c]}): {REASONS[c]}" for c in kinds] + [""]
    order = [("flag", "Flagged: the recorded number is not backed by its quote"),
             ("unverifiable", "Unverifiable by tools: check by hand")] + ([("ok", "Backed by their quotes")]
                                                                          if all_values else [])
    for key, heading in order:
        rows = sorted((r for r in result["rows"] if r["outcome"] == key),     # alike problems together, to clear at once
                      key=lambda r: (r["checks_failed"] != ["value_vs_as_reported"], r["checks_failed"],
                                     str(r["as_reported"]), r["record"]))
        if not rows:
            continue
        out += [f"## {heading} ({len(rows)})", "",
                "| ✓ | record | property | value | as reported | locator | quote | why |",
                "|---|---|---|---|---|---|---|---|"]
        for r in rows:
            num = f"{r['lower']} to {r['upper']}" if "lower" in r else r["value"]
            val = f"{'≤ ' if r['bound'] == 'upper' else '≥ ' if r['bound'] == 'lower' else ''}{num} {r['unit'] or ''}"
            why = "; ".join([f"{c}: {m}" for c, m in zip(r["checks_failed"], r["problems"])] + r["notes"])
            out.append(f"| ☐ | {_cell(r['name'] or r['record'], 50)} | {r['path']} | {_cell(val, 30)} | "
                       f"{_cell(r['as_reported'], 40)} | {_cell(r['locator'], 20)} | {_cell(r['quote'])} | {_cell(why, 160)} |")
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
    or ``held`` (no check, an incomplete one, or the machine flagged the value). ``ok`` is never ``reviewed``. A
    range has no single number to read, so it is not a key value here (its machine flags stay on the sheet)."""
    by: dict[tuple, list[dict]] = {}
    for e in checks or []:
        by.setdefault((e.get("record"), e.get("path")), []).append(e)
    rows, used = [], set()
    for r in result["rows"]:
        if "lower" in r or (key and not any(fnmatch.fnmatchcase(r["path"], k) for k in key)):     # a range: not here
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
