"""A graph from a fact record in a few calls: the model says which record each fact belongs to, code writes the values.

    python -m scale.factgraph <record folder> --out <graph folder> --model <id> [--base-url ... --key-env VAR]

A fact record (:mod:`scale.factrecord`) already holds every value with its unit, its context and its place, checked
against the source. Curating it by lines (:mod:`scale.curate_lines`) writes all of that out again, looks for numbers
left out and checks each value a second time. Here the model answers two questions only:

1. **Records** (one call): the records of the source, their properties in words, their links and its claims. A claim is
   ``CLAIM <fact> <record> ...``: the claim fact and the records that support it.
2. **Assignment** (one call per :data:`PART` facts, and one for what it left out): a line per group of facts::

       12,15 test/cu-300 faradaic_efficiency - species/c2h4
       13-14 test/cu-300 conditions temperature
       fig2b:s1 test/cu-300 result_values partial_current_density species/co
       tab1:1..4:3 test/cu-300 result_values conversion species/co2
       12 test/cu-300 electrode_potential - = -0.9 V vs RHE

   the facts by number (or series, or table cells: rows and column), the record, its property, the key or quantity kind,
   the species or material it is about, and which number, of a fact that prints several.

Code turns that into the lines :mod:`scale.lines` compiles: number, unit and evidence come from the fact, a Variable is
made per quantity, a quantity kind the unit does not fit is left off, a species nothing declares is not referred to, and
a per-product quantity without its product says so. Lines that do not compile go back once for the records (they carry
the others); an assignment that does not compile is dropped and listed in ``work/lines/summary.json``, as is every
fact with a number that no record took.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import unicodedata
from pathlib import Path

from . import curate, factrecord
from .build import Builder
from .factplace import (FORMULAS, RUNS, TESTED, TREATED, UNLIKE, Homes, a_condition, about_said, at_quantity, bare, beside_the_value, earlier_step,
                        named_in, other_quantity, printed_beside, printed_label, relative, said_kind, words)
from .lines import expand, split_top
from .sentences import numbers
from .curate_lines import (CARD_LABELS, WHOSE, CallFailed, Model, Run, compile_lines, kinds_card,
                           missing_required, rules, schema_card)

CLAIM_KINDS = ("conclusion", "generalization", "law", "mechanism", "comparison", "causal", "structure_property", "data_quality", "finding")
KINDS = {"ChemicalSpecies": "species", "CatalyticTest": "test", "Characterization": "char", "Preparation": "prep",
         "Computation": "calc"}
OF_KIND = {"species": "ChemicalSpecies", "chemicalspecies": "ChemicalSpecies", "sp": "ChemicalSpecies", "test": "CatalyticTest", "char": "Characterization",
           "characterization": "Characterization", "prep": "Preparation", "preparation": "Preparation", "calc": "Computation", "comp": "Computation",
           "computation": "Computation", "catalyst": "Catalyst", "material": "Material", "sample": "CatalystSample", "catalystsample": "CatalystSample",
           "reaction": "Reaction", "rxn": "Reaction", "cell": "ElectrochemicalCell", "feed": "Feed", "electrolyte": "Electrolyte", "reactor": "Reactor",
           "electrode": "Electrode", "inst": "Instrument", "instrument": "Instrument", "analysis": "Analysis", "state": "CatalystState",
           "model": "Model"}                             # the label an id's kind stands for, when its line gives none the schema has
LABELS = re.compile(r"\b(?:refs?|references?|tables?|figs?|figures?|schemes?|entr(?:y|ies)|eqs?|section|page|pp?)\b\.?\s*\(?[A-Z]?\d+[a-z]?(?:\s*(?:[,–-]|and|to)\s*[A-Z]?\d+[a-z]?)*|\b(?:19|20)\d\d\b", re.I)
NOTE = 400                 # characters of a fact kept beside its value
PART = 70                  # facts assigned in one call
LONG = 230_000             # characters of facts whose records one answer still holds
ASKED = 60                 # records without a sample one call about a long source names
STRETCH = 60_000           # characters of facts whose records one call of several writes
CURVES = 40                # plotted series assigned in one call: of a longer list a model leaves out many
REVIEWED = 40                                            # values in one review call
GENERAL = ("fraction", "ratio", "time", "length", "temperature", "pressure", "mass", "volume", "concentration", "electric_potential",
           "electric_current", "current_density", "electric_charge", "electronic_energy", "reaction_energy", "power", "frequency",
           "wavenumber", "area", "density", "velocity", "flow_rate", "molar_mass", "specific_surface_area", "electric_resistance",
           "area_specific_resistance", "capacitance", "viscosity", "production_rate")    # the kind of a quantity by its unit alone

SETTINGS = ("temperature", "pressure", "electrode_potential", "duration", "time", "current_density")      # what a run is made at

RECORDS = """Write the records of this source from its facts: every species, material, catalyst, sample, preparation,
characterization, test, computation and electrolyte or reactor the facts are about, and nothing the facts do not say.

- One line per record: `<kind>/<name> <Label> @<fact> | name="..."; <properties in words the schema has>`. Give every
  record a name, which says its sample when it has one, and the properties its label requires. Short names; `{a,b}` for records that differ in one word.
- **No numbers**: no `.property = value` line, no SERIES or TABLE line, no Variable. The next step attaches every number.
- One test per sample and set of conditions that the facts report results for: a run in another gas, feed, electrolyte or
  cell, or a control without one of them, is a test of its own and its name says so; one characterization per sample and
  technique; one computation per system and method. A species for each product, reactant and adsorbate with a value.
- Links right under the record: `> TYPE <target> @<fact>`, the ones the schema gives between these records (the test and
  its sample, the sample and its catalyst and preparation, the characterization and its sample). The target is the OTHER
  record, never the one above: under `test/a CatalyticTest ...` the line `> USES_CATALYST sample/a @1.2`. Every test,
  characterization and computation has a link to each sample, catalyst or material it is of.
- Then the claims of this work, one line each, at most 30, the main ones when there are more: `CLAIM <claim fact> <finding, mechanism, comparison, causal,
  structure_property or conclusion> <supporting record> <supporting record>`. Never write a
  claim's text again; leave out a claim of a cited work.
- No comments, no headings."""

AT_ONCE = "\n\nWrite the lines at once, without drafting them first."

SOME = """The facts above are one stretch of a longer source. The records written from the stretches before it are listed below by id,
label and name. Write only the records this stretch needs that the list lacks, and the links between them and the listed
ones; never write a listed record, or the same thing under another name, again, and give a new record an id the list does
not have. A link of a listed record is a line of its own, `L <TYPE> <record> <other record> @<fact>`. When the stretch needs
no new record and no link, answer `none`. Write no CLAIM line."""

CLAIMS = """The records of this source are listed above by id, label and name, and its claims by their fact ids. Write the claims of this
work, one line each, at most 30, the main ones when there are more: `CLAIM <claim fact> <finding, mechanism, comparison,
causal, structure_property or conclusion> <supporting record> <supporting record>`. Nothing else."""

LINKS = """These records do not say what they are of. For each, give the samples, catalysts, electrodes or materials of the list it was made
on, and what else the schema links it with. One line per link, both records by their ids:

    L <TYPE> <record> <other record> @<fact>

A record of a whole series has one line per sample of the series. Leave out a record that is of none of the list. Write
no new record and nothing else."""

ASSIGN = """Say which record each fact below belongs to. Code copies the numbers, so write no number and no unit (but see below). Go
through the series, the tables and then the facts in their order, one line each:

    <facts> <record> <property> <key> <about>

    n,n,n-n test/a result_values faradaic_efficiency species/b
    figX:s1 test/a result_values partial_current_density species/b
    tabX:1..4:3 test/a result_values conversion species/b

- <facts>: fact numbers with commas and ranges: neighbours with the same record, property, key and about share ONE line;
  series (`fig2b:s1,fig2b:s2`); or cells of one table column by data rows and
  column number (`tab1:1..4:3`).
- <property>: a property the record's label has (listed below): its own where one fits (`temperature`,
  `electrode_potential`, `faradaic_efficiency`), `conditions` for other settings, `result_values` for other results.
  A series or a table column always goes to `result_values`.
- <key>: in `result_values` the quantity kind from the list below, or a short name in snake_case when none is this quantity;
  in `conditions` or `properties` a short name in snake_case; else `-`.
- <about>: the `species/...` or `material/...` a per-product quantity is for; else leave it out.

**Facts with several numbers, and conditions in a fact's context.** Such a line names its number: ` = <number> <unit>` as
printed in that fact, one line per number:

    31 test/au faradaic_efficiency - species/co = 52.7 %
    31 test/au faradaic_efficiency - species/hcooh = 13.8 %
    12 test/cu-300 electrode_potential - = -0.9 V vs RHE
    12 test/cu-300 conditions electrolyte_concentration = 0.1 M

Every test, characterization and computation gets each condition its facts' contexts print with a number (potential,
current density, concentration, temperature, pressure, time, flow rate, loading) this way, ONCE per record, not per fact.

Every fact with a number, every series and every table column of this work has one line; leave out only what is about
none of the records. A result goes on the test, characterization or computation that gave it, never on a sample. No other text."""


RAISED = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺", "0123456789-+")


def _unit_apart(f: dict) -> dict:
    """A fact whose value holds its unit ("up to 13 %") with the two apart."""
    if _num(f["value"] or "")[1]:                        # a number as it stands: "5 to 7", "3e-5"
        return f
    m = re.fullmatch(r"((?:[A-Za-z ]+|[~<>≥≤≈]+ ?)?[-−+]?\d[\d.,\u2009\u202f ]*(?:(?:–|-|to|\.\.|±) ?[-−+]?\d[\d.,]*)?) ?([%°A-Za-zµμΩ][^,;()]{0,24})", str(f["value"] or "").strip())
    if m and not f["unit"] and _num(m.group(1))[1] and not re.match(r"e[-−+]?\d|[x×]\s*10", m.group(2)) \
            and not re.search(r"\s\d|^p\d", m.group(2)) and not {w.lower() for w in m.group(2).split()} & NOT_UNIT and m.group(2) not in ("facet", "facets"):
        return dict(f, value=m.group(1).strip(), unit=m.group(2).strip())
    return f


BOUNDS = {"no more than": "<=", "no less than": ">=", "below": "<", "less than": "<", "at most": "<=", "above": ">", "more than": ">", "at least": ">="}
BOUND = re.compile(r"\b(no[t]?\s+(?:more|less)\s+than|below|less than|at most|above|more than|at least)\s+(?:about |~)?(?=\d)", re.I)      # "under 30 bar" is no bound


def bounded(f: dict, number: str) -> str:
    """The sign of a number the fact gives only as a bound ("stays below 10"); nothing where the words may mean something
    else: "never below 90", "50 mV above 1.23 V", "above 43 % for bare Cu", "at least 3 to 5 h"."""
    text = plain(f"{f['value'] or ''}; {f['statement'] or ''}; {f['context'] or ''}")
    if not number[:1].isdigit() or len(prints(text, number)) != 1:
        return ""
    for m in BOUND.finditer(text):
        after = re.match(rf"{re.escape(plain(number))}(?!\d|\.\d)(.*)", text[m.end():], re.S)
        clause = re.split(r"[;,(]", text[:m.start()])[-1]
        if after and not re.search(r"\d|\b(?:not|no|never|without|nor|cannot|\w+n't)\b", clause, re.I) \
                and not re.match(r"\s*(?:\.\.|–|—|-|to\b|±)\s*\d|[^;,()]*\b(?:for|of|on|in|than)\b", after.group(1)):
            return BOUNDS[re.sub(r"\s+", " ", m.group(1).lower()).replace("not ", "no ")]
    return ""


def _num(value: str) -> tuple[str, bool]:
    """A fact's value as the lines write it, and whether it is a number."""
    v = re.sub(r"\s+", " ", str(value)).strip().replace("−", "-").replace("≈", "~").replace("≥", ">=").replace("≤", "<=")
    v = re.sub(r"(?<=\d)[, ](?=\d{3}\b)", "", v)
    v = re.sub(r"^(?:up to|at most|less than or equal to|no[t]? more than) (?:about |~)?(?=[-+]?\d)", "<=", v, flags=re.I)
    v = re.sub(r"^(?:at least|no[t]? less than) (?:about |~)?(?=[-+]?\d)", ">=", v, flags=re.I)
    v = re.sub(r"^(?:more than|greater than|over|above) (?:about |~)?(?=[-+]?\d)", ">", v, flags=re.I)
    v = re.sub(r"^(?:less than|below) (?:about |~)?(?=[-+]?\d)", "<", v, flags=re.I)
    v = re.sub(r"(?<=10)([⁻⁺]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+)", lambda m: "^" + m.group().translate(RAISED), v)
    v = re.sub(r"^(?:about|around|approximately|ca\.?|~ ) ?(?=\d)", "~", v, flags=re.I)
    v = re.sub(r"^between (\S+) and (?=[-+]?\d)", r"\1 to ", v, flags=re.I)
    v = re.sub(r"(\d(?:\.\d+)?) ?[×x] ?10\^?\{?([-+]?\d+)\}?", r"\1e\2", v)
    v = re.sub(r"(?<![\d.])10\^\{?([-+]?\d+)\}?", r"1e\1", v)
    n = r"[-+]?\d+(?:\.\d+)?(?:e[-+]?\d+)?"
    m = re.fullmatch(rf"({n}) ?(?:–|—|-|to|\.\.) ?(?:~|about |ca\.? )?({n})", v)
    if m:
        return f"{m.group(1)}..{m.group(2)}", True
    m = re.fullmatch(rf"((?:~|>=|<=|>|<)?) ?({n})(?: ?(±) ?({n}))?", v)
    if m:
        return m.group(1) + m.group(2) + (f" ± {m.group(4)}" if m.group(3) else ""), True
    return v, False


def as_range(text: str) -> str:
    """A text with the minus sign between two numbers ("18−20 nm") as a dash; the one of a power ("10−3") stays."""
    return re.sub(r"(?<=\d)−(?=\d)", lambda m: "−" if re.search(r"(?<![\d.])10$", text[:m.start()])
                  and (re.search(r"[×x]\s*10$", text[:m.start()]) or int(re.match(r"\d+", text[m.end():])[0]) <= 12) else "–", text)


def within_range(text, number: str) -> str:
    """The rising range a sentence prints a number as an end of ("at 500–600 °C"); nothing for a change ("from 40 to 3"), a
    ratio, a date, or the power of a unit before "to" ("5 °C min-1 to 500 °C")."""
    for m in re.finditer(r"(?<![\w.:−–—-])(\d+(?:\.\d+)?)\s*(?:\.\.|–|—|-|to\b)\s*(\d+(?:\.\d+)?)(?![\d:]|\.\d|\s*[-−–]\s*\d)", as_range(str(text or ""))):
        if number in m.groups() and float(m[1]) < float(m[2]) and not re.search(r"\bfrom\s*(?:about |~|≈)?$", str(text)[:m.start()], re.I):
            return m.group()
    return ""


def several(value) -> list[tuple[int, int]]:
    """Where a value prints its numbers: more than one for "CH4 (47%), C2H4 (13%)", one for a range or a tolerance."""
    text, out = as_range(str(value or "")).replace("..", "– "), []
    for a, z, xs in numbers(text):
        if not xs:
            continue
        if out and re.fullmatch(r"\s*[%°A-Za-z]{0,2}\s*(?:\.\.\.?|–|—|-|−|to|±|\+/-)\s*(?:about |~|≈)?\s*", text[out[-1][1]:a]):
            out[-1] = (out[-1][0], z)                    # the other end of a range, or a tolerance
        else:
            out.append((a, z))
    return out


def of_scale_bar(f: dict, said: str | None) -> bool:
    """Whether the number a line gives is the length of a scale bar, not another one of an image that has a scale bar."""
    n = re.search(r"\d[\d.]*", str(said or f["value"] or ""))
    text = " ; ".join(plain(f[k]) for k in ("subject", "statement", "value", "context"))
    if not n or not re.search(r"\b(?:scale bar|intensity scale)\b", text, re.I) or re.search(r"\d\s*(?:s|min|h|hours?|minutes?)$", str(said or "").strip()):
        return False                                     # "scale bar 5 µm; 5 min": the time is no length
    n = rf"(?<![\d.]){re.escape(n.group())}(?![\d]|\.\d)"
    label = re.fullmatch(r"(?!.*\b(?:with|from)\b.*scale bar)(?:[\w-]+ ){0,4}scale bars?(?:\s*\([^()]*\))?(?: [\w.-]+){0,6}", str(f["statement"] or "").strip(), re.I) \
        or re.fullmatch(r"(?:[\w-]+ ){0,3}scale bars?", str(f["subject"] or "").strip(), re.I) and not re.search(r"\bfield\b|\bestimated\b", str(f["statement"] or ""), re.I)
    label = label or re.search(r"\((?:[\w-]+ ){0,3}scale bars?\)\s*$", str(f["statement"] or ""), re.I)      # of a picture named after its sample
    return bool(label and (said is None or prints(f["value"], said.split()[0]))
                or re.search(rf"\b(?:scale bar|intensity scale)s?\b[^\d;,]{{0,14}}{n}|{n}\s?[a-zµ.]{{1,4}}\s(?:scale bar|intensity scale)\b", text, re.I))


def beside(value: str, names: list[str]) -> str | None:
    """The number of a value printed with one of the names: "CO (48.3 %)" or "48.3 % CO"."""
    at = several(value)
    for name in names:
        m = re.search(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", value, re.I) if name else None
        if not m:
            continue
        after = next(((a, z) for a, z in at if 0 <= a - m.end() <= 4), None)
        before = next(((a, z) for a, z in at if 0 <= m.start() - z <= 4), None)
        got = (after or before) if value[m.end():m.end() + 2].strip(" =:")[:1] in ("(", "") or not before else before
        if got:
            unit = "%" if value[got[1]:got[1] + 2].strip().startswith("%") else ""
            return f"{value[got[0]:got[1]].rstrip('% ').strip()} {unit}".strip()
    return None


REVIEW = """Values were moved from the facts of a paper onto the records of a graph. Each item below gives a fact and where one of its
values was put: the record's label, name and links, then the quantity and value. Find the ones from which a reader of the graph would learn
something false:

- the record is of another sample, material, electrode, reactor, instrument, method or condition than the fact's;
- the quantity's name is not what the number is (a volume called a conductivity, a combined efficiency given to one product, a scale bar or
  an amount of ink given as a property of the sample, another work's value given as this one's, a phase's or product's value given to
  another phase or product).

A record of the fact's own sample, of the group it belongs to, or of the whole series is right, and so is a more general name of the
quantity. Most items are right: write nothing for those. For each false one, one line:

`<item> -> <record id>` when a record of the list is the right one;
`<item> -> new <name of the sample or thing, as the fact has it>` when the list has the kind of record but not of that sample;
`<item> -> none` when no record fits;
`<item> as <the quantity's right name>` when only the name is wrong.

`none` alone when every item is right. No other word."""


def unit_of(value: str, number: str, units: str | None, said: str | None) -> str | None:
    """The unit of one number of a fact that states several units ("15% FeCo, 41 (600 °C)" in "wt%, nm"): the one printed
    after it, else the only one no other number has. ``""`` when that leaves a choice; ``said`` when the fact has one unit."""
    each = [u.strip() for u in re.split(r",\s+|;\s*|\s+and\s+", units or "") if u.strip()]
    if len(each) < 2 or number not in value:
        return said
    short = {u: re.sub(r"^(?:wt|at|mol|vol)\.?\s*(?=%)", "", u) for u in each}
    after = {}
    for m in re.finditer(r"\d+(?:\.\d+)?", re.sub(r"\([^)]*\)", lambda g: " " * len(g.group()), value)):
        rest = value[m.end():].lstrip()
        after[m.group()] = next((u for u in each if rest.startswith((u, short[u]))), None)
    if after.get(number):
        return after[number]
    if number not in after:                              # a number in brackets, such as the temperature of the cell's value
        return said if said and said not in each else ""
    free = [u for u in each if u not in after.values()]
    return free[0] if len(free) == 1 else ""


NOT_UNIT = set("a after all an and are as at before by during each for from in into is of on or over per's than the then to under until up was were "
               "when while with within".split())          # a word that ends what can be the unit of the number before it


def plain(x) -> str:
    """A text with its signs and raised digits as typed ones."""
    return str(x or "").replace("−", "-").replace("μ", "µ").replace("⁻", "-").translate(RAISED)


EXPONENT = re.compile(r"(?<![A-Za-z])(?:[mkcµn]?(?:g|m|L|s|A|V|W|M|h)(?:_?(?:cat|metal))?|min|mol|mmol|µmol|cat|metal|bar|Pa)-[1-3]$|(?<![A-Za-z\d ])K-1$|(?<=[A-Za-z\d] )K-1$")   # the 1 of "h-1" is no number
PER = re.compile(r"/?\s?(?:[mkµ]?g(?:_?[A-Za-z]{1,9})?|cat|catalyst|metal|[cmkµn]?m|m?L|s|min|hr?|[mµ]?mol|K|V|m?A|bar|Pa|atm)(?:-[1-3])|"
                 r"/\s?(?:[mkµ]?g(?:_?cat)?|[cmkµn]?m[23]?|m?L|s|min|hr?|[mµ]?mol)")      # a word of a unit that divides: "gcat-1", "/h"; no ZSM-5


def _exponent(text: str, m: re.Match) -> bool:
    """Whether a number is the power of a unit ("h-1"), not the end of a range ("1 h-3 h")."""
    unit = EXPONENT.search(text[:m.end()])
    if not unit:
        return False
    one, times = unit.group().split("-")[0], r"(?:s|min|h|hr|hours?|days?|d)"
    after = rf"{re.escape(one)}|{times}" if re.fullmatch(times, one) and re.search(r"\d\s*$", text[:unit.start()]) else re.escape(one)      # "30 min-2 h"
    return not re.match(rf"\s*(?:{after})(?![A-Za-z-])", text[m.end():])


def prints(text, number: str) -> list[re.Match]:
    """Where a text prints a number, as a whole one: 5 is not in "43.5", and 7 not in "Cu-7C"."""
    n = re.escape(plain(number).lstrip("<>=~ "))
    return [m for m in re.finditer(rf"(?<![\d.])(?<!\d,)(?<!\de)(?<!\de[-+]){n}(?!\d|\.\d|,\d{{3}}(?!\d))", plain(text))
            if not _exponent(plain(text), m) and not (re.search(r"(?<![\dA-Za-z])[A-Z][A-Za-z]*-$", plain(text)[:m.start()]) and re.match(r"(?![VKAMW]\b)[A-Z]", plain(text)[m.end():]))] if n else []


def unit_after(text: str, m: re.Match, real) -> tuple[str | None, list[str]]:
    """(the unit a text prints after a number, or after the list or range it opens; the words that follow it)."""
    if re.search(r"\bp[HK]a?\s*(?:=|~|of|is|was)?\s*$", text[:m.start()]):
        return None, []
    more = re.match(r"(?:\s*(?:–|—|-|to|and|or|,|/|±|\.\.)\s*[-+]?\d[\d.]*(?![\d:]))*\s*", text[m.end():])
    rest = re.split(r"[,;()]", text[m.end() + more.end():])[0].split()
    stop = next((k for k, w in enumerate(rest) if w.lower() in NOT_UNIT or w[0].isdigit()), len(rest))
    rest = rest[:stop]
    k = next((k for k in range(min(4, len(rest)), 0, -1) if real(" ".join(rest[:k]))), 0)
    if k and len(rest) > k + 1 and re.fullmatch(r"vs\.?|versus", rest[k]):      # a potential keeps its reference
        k += 2
    end = k
    while k and end < len(rest):                         # "L CO2 gcat-1 h-1": a unit goes on past the substance it counts
        if PER.fullmatch(rest[end]):
            k = end = end + 1
        elif end - k < 2 and re.fullmatch(r"(?:[A-Z][a-z]?\d*)+|g|gas", rest[end]):
            end += 1
        else:
            break
    return " ".join(rest[:k]) or None, rest


def own_unit(f: dict, number: str, said: str | None, real) -> str | None:
    """As ``_own_unit`` says, with 10³ read as 10^3, not 103, and the fact's own unit given back as the fact writes it."""
    raised = lambda t: re.sub(r"(?<![\d.])10(?=[⁻⁺]?[⁰¹²³⁴⁵⁶⁷⁸⁹])", "10^", t) if isinstance(t, str) else t  # noqa: E731
    got = _own_unit({**f, **{k: raised(f.get(k)) for k in ("value", "context", "statement", "subject", "unit")}}, raised(number), raised(said), real)
    around = [(t[:m.start()], t[m.end():]) for k in ("value", "context", "statement") for t in [plain(raised(f.get(k)))] for m in prints(t, raised(number))]
    money = {m[1] if m and (m[1] != "$" or x.count("$") % 2) else "" for x, _ in around for m in [re.search(r"([$€£¥])\s?(?:\d[\d.]*\s*(?:–|—|-|to|\.\.)\s*)?$", x)]}
    if got != "" and len(money) == 1 and "" not in money and not re.search(r"[$€£¥]|\b(?:USD|EUR|GBP|CNY|RMB|JPY|dollars?|euros?)\b", got or "", re.I):
        sign, per = money.pop(), next((m[1] for _, x in around for m in [re.match(r"\s?/\s?([A-Za-z]\w*)", x)] if m), "")
        got = f"{sign} {got}" if got else sign + (f"/{per}" if per else "")      # "$0.12 kWh-1": the sign stands before the number
    return f["unit"] if got and got == raised(f["unit"]) else got


def _own_unit(f: dict, number: str, said: str | None, real) -> str | None:
    """The unit of a number a line names: the one the fact prints after that number, never the line's own word for it. The
    line's unit only says which is meant when the fact prints the number twice. ``""`` when the fact does not say that the
    number has the line's unit. ``real``: whether a text is a unit."""
    said = re.sub(r"\s+", " ", plain(said)).strip() or None
    said = None if said in ("1", "-") or re.match(r"[~<>=≈]*\s*[-+]?(?!10(?:\^|[-+]\d))[\d.]", said or "") else said      # another number is no unit
    units = f["unit"]
    each, parts = (re.split(r"\s+/\s+", str(f[k] or "").strip()) for k in ("unit", "value"))
    at = [k for k, x in enumerate(parts) if prints(x, number)]
    if len(each) == len(parts) > 1 and len(at) == 1:     # "4 / 8" in "cm-1 / -": each number has its own
        mine = each[at[0]].strip()
        if any(x.strip() in ("-", "–", "—", "1") for x in each) or any(
                unit_after(plain(f[k]), m, real)[0] == plain(mine) for k in ("context", "statement") for m in prints(f[k], number)):
            return None if mine in ("-", "–", "—", "1") else mine
    texts = [plain(f[k]) for k in ("value", "context", "statement", "subject")]
    whole = " ; ".join([*texts, plain(units)])
    references = set(re.findall(r"\b(?:vs\.?|versus)\s+(\S+?)(?=[\s,;()]|$)", whole))
    found = [(k == 0, *unit_after(t, m, real)) for k, t in enumerate(texts) for m in prints(t, number)]
    in_value = any(v for v, _, _ in found)
    many = len([u for u in re.split(r",\s+|;\s*|\s+and\s+", units or "") if u.strip()]) > 1
    if said:
        for v, unit, rest in found:
            unit = unit or (plain(units) if v and units and not many else None)
            if unit and (unit == said or unit.startswith(said + " ")):
                return units if unit == plain(units) else unit
            if unit and said.startswith(unit + " vs") and references == {said.split()[-1]}:
                return said                              # the reference stands elsewhere, and there is only one
            if not unit and rest[:len(said.split())] == said.split():
                return said
    if in_value and many:
        return unit_of(str(f["value"]), number, units, said)
    if in_value and units:
        return units
    printed = list(dict.fromkeys(unit for _, unit, _ in found if unit))
    if printed:                                          # "5 h at 5 bar": which one is meant, nothing says
        return printed[0] if said or len(printed) == 1 else ""
    if said:                                             # a unit no other number has: "overpotential (mV)"
        first = [whole[:m.start()] for m in re.finditer(rf"(?<!\w){re.escape(said.split()[0])}(?!\w)", whole)]
        return said if any(not re.search(r"\d\s*$", x) for x in first) and all(w in whole for w in said.split()) else ""
    return None


def as_rebuilt(facts: list[dict]) -> list[dict]:
    """The facts with their table cells addressed as the rebuilt tables number them (:func:`factrecord.as_folder`): the
    rows and columns that hold facts, from 1. A record's own numbers are the source's, where a column that names the
    samples, or a row without a fact, counts too."""
    rows: dict[str, set] = {}
    cols: dict[str, set] = {}
    for f in facts:
        if "table" in f:
            key, i, j = f["table"].rsplit(":", 2)
            rows.setdefault(key, set()).add(int(i))
            cols.setdefault(key, set()).add(int(j))
    row = {k: {i: n for n, i in enumerate(sorted(v), 1)} for k, v in rows.items()}
    col = {k: {j: n for n, j in enumerate(sorted(v), 1)} for k, v in cols.items()}

    def moved(f: dict) -> dict:
        key, i, j = f["table"].rsplit(":", 2)
        return {**f, "table": f"{key}:{row[key][int(i)]}:{col[key][int(j)]}"}
    return [moved(f) if "table" in f else f for f in facts]


def two_parts(text: str) -> str:
    """The records' ids with one slash, as every later step reads them: "test/cpe/cu-1" is test/cpe-cu-1, in its links too."""
    deep = set(re.findall(r"(?m)^[\s`*-]*(?:[A-Z]\w+\s+)?([a-z]\w*/[\w.-]+/)(?=[\w.{-]+[\w.{},/-]*\s)", text))
    changed = False
    for x in sorted(deep, key=len, reverse=True):
        text, before = re.sub(rf"(?:(?<![\w/.-])|(?m:(?<=^-))){re.escape(x)}(?=[\w.{{-])", x[:-1] + "-", text), text
        changed |= text != before
    return two_parts(text) if changed else text


def series_named(text: str) -> list[str]:
    """The series and cells an assignment's first word names: "fig2:s1,fig2:s3..s5" is four."""
    out = []
    for part in re.split(r"[,;]\s*", text):
        m = re.fullmatch(r"(\w+):s(\d+)(?:\.\.|-|–)(?:\1:)?s?(\d+)", part)
        if m and int(m[2]) <= int(m[3]) < int(m[2]) + 200:
            out += [f"{m[1]}:s{n}" for n in range(int(m[2]), int(m[3]) + 1)]
        else:
            out += re.findall(r"\w+:s\d+", part)
    return list(dict.fromkeys(out))


CITED = r"@\s*[\w.:-]+(?:\s*[,;]\s*@?[\w.:-]+(?![\w.:/-])|\s+@?S?\d+\.\d+(?!\w))*[,;]?"      # "@1.2", "@1.2, 1.3", "@1.2 1.3"

ITEM = r"[a-z0-9{][\w{},.-]*$"           # what may follow an id and a comma: "cu-2", not the name "CO"


def listing(text: str) -> str:
    """ "a, b and c-1" with a comma for the word."""
    return re.sub(r",\s*(?:and|&)\s+|\s+(?:and|&)\s+(?=[a-z][\w.]*[\d{-])", ", ", text)


def refs(text: str, rest: list[str] | None = None) -> list[str]:
    """The record ids of a line, each whole with its braces and without the marks around it; "sample/a,b" is two. The words
    that are none go to ``rest``."""
    text = re.sub(r"->|\*\*|[\[\]<>\"'`=]|[:+](?=[\w.-]+/)", " ", listing(text))      # "supports=[test/a]"
    out, kind = [], ""
    for sep, x in re.findall(r"([\s,;()]*)((?:\{[^{}]*\}|\([^()\s]*\)|[^\s,;()])+)", text):      # "sample/cu(111)" is one id
        if x[0] == "(":
            out += refs(x.strip("()"), rest)
            kind = ""
            continue
        x = (x.strip("*") if x[0] == "*" else x).rstrip(".:")
        if re.match(r"[\w.-]+/\S", x):
            kind = x.split("/")[0]
            out.append(x)
        elif "," in sep and kind and re.match(ITEM, x) and x not in CLAIM_KINDS and x not in ("and", "or"):
            out.append(f"{kind}/{x}")
        else:
            kind = ""
            if rest is not None and re.search(r"\w", x):
                rest.append(x)
    return out


def each(line: str, named: bool = False) -> list[str]:
    """A record line for several records as a line for each, an item of their names' braces for each too; with ``named`` only
    where the names are in braces."""
    head, bar, rest = line.partition("|")
    ids = expand(head.split()[0])
    group = re.compile(r"\{([^{}:\"]*,[^{}:\"]*)\}")
    if len(ids) < 2 or named and ("{1}" in rest or not any(m.group(1).count(",") + 1 == len(ids) for m in group.finditer(rest))):
        return [line]
    pick = lambda k: lambda m: m.group(1).split(",")[k].strip() if m.group(1).count(",") + 1 == len(ids) else m.group()  # noqa: E731
    out = []
    for k, (rid, parts) in enumerate(ids):
        own = group.sub(pick(k), rest)
        for n, x in enumerate(parts, 1):
            own = own.replace(f"{{{n}}}", x)
        out.append(" ".join([rid, *head.split()[1:]]) + (f" | {own.strip()}" if bar else ""))
    return out


def word_of(x: str, allowed: list | dict) -> str | None:
    """The schema's word for one written another way: ``Sol-gel`` is ``sol_gel``."""
    plain = lambda w: re.sub(r"[\s_-]+", "_", w.strip(" \"'").lower())  # noqa: E731
    return x if x in allowed else next((w for w in allowed if plain(str(w)) == plain(x)), None)


class Short(Run):
    """The records and the assignment of a fact record's facts (module docstring)."""

    def __init__(self, folder: Path, rec: dict, model: Model, repo: Path | None = None, workers: int = 4,
                 placer: Model | None = None):
        super().__init__(folder, model, repo, workers, fix_rounds=1, more_parts=0)
        self.rec = rec
        self.dropped: list[str] = []
        self.again: set[str] = set()                    # ids given to another thing than the one that had them
        self.failures: dict[str, str] = {}              # {call: why it failed}
        self.placer = placer or model                    # the assignment: many short lines, little to think about
        self.b0 = Builder(self.folder, self.repo)
        self.ids = self.sentence_ids()               # by the text, which prints the record's own cell addresses
        self.rec = rec = {**rec, "facts": as_rebuilt(rec["facts"])}
        self.series = {f["figure"]: f for f in rec["facts"] if "figure" in f}
        spec = self.b0.spec
        self.system = ("You turn the facts recorded from one scientific source into the records of a knowledge graph. "
                       "Write only lines, in one fenced block; never invent anything.\n\n" + WHOSE + "\n\n" + rules(self.repo)
                       + "\n\n# Schema\n\n" + schema_card(spec, [x for x in CARD_LABELS if x not in ("Variable", "Hypothesis")]))
        self.context = "# The facts\n\n" + self.facts_text(lambda f: True) + "\n\n" + self.plotted()

    reviewer: Model | None = None                        # the model that reviews the placements (default: the graph's)
    told: dict[tuple, str] = {}                          # what the review said, set by :meth:`review`
    reviewed = 0

    def sentence_ids(self) -> dict[str, dict]:
        """Each sentence of the record's text that states a fact: {sentence id: fact}; a fact of several sentences has
        the one that prints its value."""
        ix = self.b0.tools.index()
        squash = lambda s: re.sub(r"\W+", "", s)
        told = [f for f in self.rec["facts"] if "figure" not in f and ("table" not in f or factrecord.worded(f))]
        alone = [squash(factrecord.as_text(dict(self.rec, names=[], title="", facts=[f]), drawn=False).split("source.", 1)[1])
                 for f in told]
        out: dict[str, dict] = {}
        at, best = 0, {}
        for page in ix.order:
            for sid in ix.ids(page):
                raw = ix.get(sid)
                text = squash(raw)
                k = next((k for k in range(at, min(at + 40, len(told))) if text and text in alone[k]), None)
                if k is None:
                    continue
                at = k
                value = squash(str(told[k]["value"] or ""))
                if k not in best or (value and value not in squash(ix.get(best[k])) and value in text):
                    best[k] = sid
        for k, sid in best.items():
            out[sid] = _unit_apart(told[k])
        self.unmatched = [f"{f['subject']} | {f['statement']} | {f['value']}" for k, f in enumerate(told) if k not in best and (f["value"] or f["type"] == "claim")]
        return out

    def names(self) -> list[str]:
        """The record's names, without the sentences of the source they are from: a fact's id looks the same."""
        return ["Name: " + re.sub(r"\s*\|\s*[S\d., -]*$", "", n) for n in self.rec["names"]]

    def facts_text(self, keep) -> str:
        """One line per fact: id, type (* a cited work's), subject | statement | value | context."""
        out = self.names()
        for sid, f in self.ids.items():
            if keep(f):
                out.append(f"{sid} {f['type'][:1].upper()}{'*' if f['cited'] else ''} "
                           + self.line_of(sid))
        return "\n".join(out)

    def line_of(self, sid: str) -> str:
        f = self.ids[sid]
        return " | ".join(x for x in (f["subject"], f["statement"], f"{f['value'] or ''} {f['unit'] or ''}".strip(), f["context"]) if x)

    def plotted(self, only: list[str] | None = None, tables: bool = True) -> str:
        """The series (``only`` these) and tables, without their points and cells."""
        out = ["# Plotted series (id, subject | quantity (unit) against x | context | values)"]
        for key, f in self.series.items():
            if only is not None and key not in only:
                continue
            ys = [y for _, y in f["points"] if isinstance(y, (int, float))]
            out.append(f"{key} {f['subject']} | {f['statement']} ({f['unit'] or '1'}) against {f['x']} ({f['x_unit'] or '1'})"
                       + (f" | {f['context']}" if f["context"] else "") + (f" | {len(ys)}: {min(ys):g}..{max(ys):g}" if ys else ""))
        if not tables:
            return "\n".join(out)
        out.append("\n# Tables (data rows from 1; columns by number)")
        under = {tuple(f["table"].split(":")[:2]): m.group(1) for f in self.rec["facts"] if "table" in f
                 for m in [re.search(r"in the rows under the header ([^;]+)", f["context"] or "")] if m}
        for t in (json.loads((self.folder / "work" / "doc_map.json").read_text(encoding="utf-8")) or {}).get("tables") or []:
            rows = [r.split("\t") for s in t["segments"] for r in (self.folder / s["tsv"]).read_text(encoding="utf-8").splitlines()]
            out.append(f"{t['key']}: " + " | ".join(f"[{j}] {h}" for j, h in enumerate(rows[0]) if j))
            out += [f"  row {i}: {r[0]}" + (f" (under {under[t['key'], str(i)]})" if (t["key"], str(i)) in under else "") for i, r in enumerate(rows[1:], 1)]
        return "\n".join(out)

    # ---- the records
    def records(self) -> str:
        said = None
        for n in range(2 if len(self.context) <= LONG else 0):
            try:
                said = self.ask("records", RECORDS + (AT_ONCE if n else ""))
                break
            except CallFailed:
                continue
        if said is None:                                 # too much for one answer
            said = self.in_stretches()
        text = self.linked(self.mend(self.claims(self.name_runs(self.tidy(said)))))
        problems = [p for p in self.trouble(text) if "(required for a" in p or "is not one of" in p]
        if len(problems) > 2:                            # what only the source's facts can say goes back once
            try:
                text = self.fix("records", text, problems, 1)
            except CallFailed as e:
                self.failures["records.fix1"] = str(e)
        return self.drop(self.apart(text))

    def stretches(self) -> list[str]:
        """The facts, and then the plotted series and tables, in pieces of about ``STRETCH`` characters. Each piece starts with
        the heading, and the table, its first line is under."""
        out: list[str] = []
        for whole in (self.facts_text(lambda f: True), self.plotted()):
            piece: list[str] = []
            part, table = "", ""
            for line in whole.splitlines():
                if line.startswith("Name: "):            # every stretch is told them
                    continue
                if piece and sum(map(len, piece)) + len(line) > STRETCH:
                    out.append("\n".join(piece))
                    piece = [x for x in (part, table if line.startswith("  row ") else "") if x and x != line]
                if line.startswith("# "):
                    part, table = line, ""
                elif part.startswith("# Tables") and not line.startswith("  row "):
                    table = line
                piece.append(line)
            out.append("\n".join(piece))
        return [x for x in out if re.search(r"(?m)^(?:S?\d+\.\d+ |\S+:s\d+ |  row \d+:)", x)]

    def listed(self, text: str) -> dict[str, tuple[str, dict]]:
        """The records of ``text``: {id: (label, properties)}."""
        b = Builder(self.folder, self.repo)
        compile_lines(b, text, self.figures)
        return {"/".join(i.rsplit("/", 2)[-2:]): (n["label"], n["props"]) for i, n in b.nodes.items() if n["label"] not in ("Claim", "Variable")}

    def next_stretch(self, text: str, said: str) -> str:
        """The lines ``said`` of one more stretch, fit to stand after ``text``: another thing under an id that is taken gets
        its own id, and a record written again keeps what it says first. A ``USE`` line says whose the links after it are."""
        have = self.listed(text)
        nodes, known = self.b0.spec["nodes"], {k.lower(): k for k in have}
        named = {str(v): k for k, (_, props) in have.items() for v in (props.get("name"), props.get("formula")) if v}
        rows = [x for x in self.tidy(said).splitlines() if x.strip() and not re.match(r"\W*(?:CLAIM\b|none\W*$)", x)]
        record = lambda x: next((m for m in [re.match(r"^(\S+/\S+)\s+([A-Z]\w*)\b", x)] if m and m.group(2) in nodes), None)  # noqa: E731
        taken = set(known) | {i.lower() for x in rows for m in [record(x)] if m for i, _ in expand(m.group(1))}
        new: dict[str, str] = {}                         # {an id of this stretch: the id it gets}
        for raw in rows:
            m = record(raw)
            for one in each(raw) if m else []:
                rid = one.split()[0]
                same = next((i for i, (label, props) in have.items() if label == m.group(2) in ("ChemicalSpecies", "Material")
                             and re.search(rf'\bname="{re.escape(str(props.get("name")))}"', one)), None)
                if same and rid not in new:              # a listed species or material, whatever id it got here
                    new[rid] = same
                if rid in new or rid.lower() not in known:
                    continue
                new[rid] = known[rid.lower()]
                if "|" not in one or not self.another(have[new[rid]], m.group(2), one):
                    continue                             # the record itself, or a heading
                k = 2
                while f"{rid}-{k}".lower() in taken and not (
                        f"{rid}-{k}".lower() in known and not self.another(have[known[f"{rid}-{k}".lower()]], m.group(2), one)):
                    k += 1
                new[rid] = known.get(f"{rid}-{k}".lower(), f"{rid}-{k}")
                taken.add(new[rid].lower())
                self.again.add(new[rid].lower())

        def renamed(m: re.Match | str) -> str:
            whole = m if isinstance(m, str) else m.group()
            one = whole.rstrip(".,:;")
            ids = [i for i, _ in expand(one)]
            if not any(new.get(i, i) != i for i in ids):
                return whole
            tail = re.fullmatch(r"([^{}]*)\{[^{}]*\}", one)       # "sample/{a,c}": the names stay in their braces, in step with others
            got = [new.get(i, i) for i in ids]
            tail = tail if tail and all(i.startswith(tail.group(1)) for i in got) else None
            return f"{tail.group(1)}{{{','.join(i[len(tail.group(1)):] for i in got)}}}" if tail else " ".join(got)
        apart = lambda x: " " in renamed(x)      # its ids are of two kinds now  # noqa: E731
        out, under, whose = [], False, ""
        for raw in rows:
            link = re.match(r"^(?:([<>])|L\b)\s*([A-Z_]+)\s+([^|]*)", raw)
            said = re.sub(CITED, " ", link.group(3)) if link else ""
            other: list[str] = []
            ids = refs(said, other) if not any(x in named for x in re.split(r"[\s,;]+", said)) else []
            if ids and (whose or not link.group(1)):
                self.unread(raw, other)
                mark, cited = link.group(1), " ".join(re.findall(CITED, raw))
                own = {i for i, _ in expand(whose)} if whose else set()
                if mark and not (len(ids) > 1 and {i for i, _ in expand(ids[0])} <= own):
                    ids = [whose, *ids]
                elif mark:                               # the line names its own record
                    mark = ""
                if any(apart(x) for x in ids):           # no one line can say it: a line per link
                    out += [f"L {link.group(2)} {' '.join(new.get(i, i) for i in ((b, a) if mark == '<' else (a, b)))} {cited}".strip()
                            for two in ids[1:] for a, b in self.paired(ids[0], two)]
                else:
                    out.append(f"{mark or 'L'} {link.group(2)} {' '.join(renamed(x) for x in ids[1 if mark else 0:])} {cited}".strip())
                continue
            head, bar, rest = raw.partition("|")
            head = re.sub(r"[\w.-]+/[\w.{},-]+", renamed, head).strip()
            line = f"{head} |{rest}" if bar else head
            m = record(raw)
            if m:
                whose, under = m.group(1), not apart(m.group(1))
                mine = [(i, i + x[len(x.split()[0]):]) for x in each(raw) for i in [new.get(x.split()[0], x.split()[0])]]
                if head == raw.partition("|")[0].strip() and not any(i in have for i, _ in mine):
                    lines = each(line, named=True)
                    out += lines + ([f"USE {m.group(1)}"] if len(lines) > 1 else [])
                    continue
                for i, x in mine:
                    front, _, more = x.partition("|")
                    keep = [y.strip() for y in split_top(more, ";") if y.strip() and not (i in have and y.partition("=")[0].strip() in have[i][1])]
                    out.append(front.strip() + (" | " + "; ".join(keep) if keep else ""))
                out += [f"USE {renamed(whose)}"] if under else []
            elif re.match(r"^(?:USE\s+)?[\w.-]+/[\w.{},-]+:?\s*(?:@\S+)?$", raw):
                whose = next(iter(refs(raw)), "")
                under = bool(whose) and not apart(whose)
                out += [f"USE {renamed(whose)}"] if under else []
            elif line[0] in "<>" and not under:
                self.dropped.append(f"{raw} (no record above it)"[:160])
            else:
                if line[0] in "<>":                      # a record named by its name
                    line = " ".join(named.get(x, x) if n > 1 else x for n, x in enumerate(line.split()))
                out.append(line)
        return "\n".join([text, *out]).strip()

    def unread(self, line: str, words: list[str]) -> None:
        """Lists the words of a link that are no id: a name, or something nobody could read."""
        words = [x for x in words if x not in ("and", "or")]
        if words:
            self.dropped.append(f"{line.strip()} (not read: {' '.join(words)})"[:160])

    def paired(self, one: str, two: str) -> list[tuple[str, str]]:
        """The ids of ``one`` with those of ``two`` each is linked to. Two brace lists go item by item when they name the same
        items ("{a,b}", "{cu-a,cu-b}"), whatever their order; else each goes with all."""
        (a, x), (b, y) = (([i for i, _ in got], ["-".join(parts).lower() for _, parts in got]) for got in (expand(one), expand(two)))
        if len(a) == len(b) > 1 and all(x) and all(y):
            if len(set(x)) == len(x) and set(x) == set(y):
                return [(a[k], b[y.index(w)]) for k, w in enumerate(x)]
            old = lambda w: re.sub(r"(?<=\w)-\d+$", "", w) if any(i.endswith(w) for i in self.again) else w  # noqa: E731
            if all(v in w or w in v or old(v) in w or old(w) in v for v, w in zip(x, y)):
                return list(zip(a, b))
        return [(v, w) for v in a for w in b]

    @staticmethod
    def another(have: tuple[str, dict], label: str, line: str) -> bool:
        """Whether a record line under a taken id is of another thing than the record that has it: another label, another
        formula, a name the same but for its capitals (Co, CO), or, for what has no formula, a name neither of which holds the other."""
        if have[0] != label:
            return True
        said = {k: unicodedata.normalize("NFKC", m.group(1)).strip() for k in ("name", "formula") for m in [re.search(rf'\b{k}="?([^";]+)', line)] if m}
        was = {k: unicodedata.normalize("NFKC", str(have[1].get(k) or "")) for k in ("name", "formula")}
        if said.get("formula") and was["formula"]:
            return said["formula"] != was["formula"]
        one, two = said.get("name", ""), was["name"]
        if not one or not two or one == two:
            return False
        if one.lower() == two.lower():
            return len(one) < 4                          # a formula or an element, not a word written with a capital
        if label in ("ChemicalSpecies", "Material", "Reaction"):
            return False                                 # one thing has many names: CO, carbon monoxide
        a, b = (set(re.findall(r"\w+", x.lower())) for x in (one, two))
        return not (a <= b or b <= a)

    def in_stretches(self) -> str:
        """The records of a source too long for one answer: a call per stretch of its facts, each told the records there
        are, and one for the claims. A stretch no call answers is named in ``failures``."""
        text, parts, failed = "", self.stretches(), ""
        names = "\n".join(self.names())

        def told() -> str:
            return "\n".join(f"{i} {label} | {str(props.get('name', ''))[:80]}" for i, (label, props) in self.listed(text).items())
        for k, part in enumerate(parts, 1):
            for n in range(3):
                try:
                    said = self.ask(f"records{k}", RECORDS + "\n\n" + SOME + (AT_ONCE if n else "") + "\n\n# The records there are\n\n"
                                    + (told() or "none yet"), context=f"# The facts, stretch {k} of {len(parts)}\n\n{names}\n\n{part}")
                    text = self.next_stretch(text, said)
                    self.failures.pop(f"records{k}", None)
                    break
                except CallFailed as e:
                    self.failures[f"records{k}"] = failed = str(e)
        if not self.listed(text):
            raise CallFailed(failed or "records: the answers name no record")
        claims = "\n".join(f"{sid} {self.line_of(sid)}" for sid, f in self.ids.items() if f["type"] == "claim" and not f["cited"])
        if claims:
            try:
                said = self.tidy(self.ask("claims", CLAIMS, context=f"# The records\n\n{told()}\n\n# The claims\n\n{claims}"))
                own = [m.group(1) for x in said.splitlines() for m in [re.match(r"\W*(?:CLAIM\b\s*(.*)|(?=@?S?\d+\.\d+\b))", x)] if m
                       for m in [re.match(r"\W*(?:CLAIM\b\s*)?(.*)$", x)]]
                text += "".join(f"\nCLAIM {x}" for x in own)
                if not own:
                    self.failures["claims"] = "claims: the answer names no claim"
            except CallFailed as e:
                self.failures["claims"] = str(e)
        return text.strip()

    def cited_by(self, text: str, records: set[str]) -> str:
        """The facts the lines of ``records`` cite, with their neighbours."""
        cited: dict[str, None] = {}
        for raw in text.splitlines():
            m = re.match(r"(\S+/\S+) [A-Z]\w* (@.*?)(?: \||$)", raw)
            if m and records & {i for i, _ in expand(m.group(1))}:
                cited |= dict.fromkeys(re.findall(r"S?\d+\.\d+", m.group(2)))
        return "\n".join(self.names()) + "\n\n" + self.excerpt(cited)

    def linked(self, text: str) -> str:
        """The records with a link from each test, characterization and computation to what it is of: the sample its name or
        id says, and for the others what one more call says. Without it nothing tells whose a value on it is."""
        b = Builder(self.folder, self.repo)
        compile_lines(b, text, self.figures)
        prefix = b.rid("x/y")[:-3]
        homes = Homes(b.nodes, [(k["type"], k["source"], k["target"]) for k in b.links], self.rec["names"],
                      lambda i: i[len(prefix):] if i.startswith(prefix) else i, b.spec["edges"])
        at = {m.group(1): m.group(2) for m in re.finditer(r"(?m)^(\S+/\S+) [A-Z]\w* @([S\d.]+)", text)}
        at = {rid: v for k, v in at.items() for rid, _ in expand(k)}
        runs = [i for i, n in b.nodes.items() if n["label"] in ("CatalyticTest", "Characterization", "Computation")]
        more, open_ = [], []
        for i in runs:
            if homes.tied(i):
                continue
            own = homes.own(i) or set(named_in(homes.short(i).split("/")[1], homes.samples))
            got = [t for x in sorted(own) for t in [homes.tie(i, x)] if t and b.nodes[t[1]]["label"] != "Material"]      # a binder is named too
            more += [f"L {t} {homes.short(i)} {homes.short(o)} @{at.get(homes.short(i), next(iter(self.ids), '1.1'))}" for t, o in got]
            if not got:
                open_.append(i)
        if open_ and homes.samples:
            of = [f"{homes.short(i)} {n['label']} | {n['props'].get('name', '')}" for i, n in b.nodes.items() if n["label"] not in ("Claim", "Variable")]
            line = dict(zip((i for i, n in b.nodes.items() if n["label"] not in ("Claim", "Variable")), of))
            long, said = len(self.context) > LONG, []
            size = ASKED if long else len(open_)         # of a long source, some records at a time with the facts they cite
            for k in range(0, len(open_), size):
                part, label = open_[k:k + size], "links" + (str(k // size + 1) if long else "")
                try:
                    said += self.ask(label, LINKS + "\n\n# The records without\n\n" + "\n".join(line[i] for i in part)
                                     + "\n\n# All records\n\n" + "\n".join(of),
                                     context=self.cited_by(text, {homes.short(i) for i in part}) if long else None).splitlines()
                except CallFailed as e:
                    self.failures[label] = str(e)
            more += [x for x in self.mend("\n".join([text, *(y.strip().lstrip("-* ") for y in said
                     if re.match(r"\W*L [A-Z_]+ \S+/\S+ \S+/\S+", y))])).splitlines() if x.startswith("L ")]
        have = set(text.splitlines())
        return "\n".join([text, *(x for x in dict.fromkeys(more) if x not in have)])

    @staticmethod
    def apart(text: str) -> str:
        """The lines without the links that join a record to itself."""
        cur, out = "", []
        for raw in text.splitlines():
            tok = raw.split("@")[0].split()
            if len(tok) > 1 and "/" in tok[0] and tok[1][:1].isupper():
                cur = tok[0]
            if len(tok) == 4 and tok[0] == "L" and tok[2] == tok[3] or len(tok) == 3 and tok[0] in "<>" and tok[2] == cur:
                continue
            out.append(raw)
        return "\n".join(out)

    def claims(self, text: str) -> str:
        """``CLAIM`` lines written out from their facts."""
        out, n, claimed = [], 0, {}
        for raw in text.splitlines():
            if not re.match(r"^\W*CLAIM\b", raw):
                out.append(raw)
                continue
            m = re.match(r"^\W*CLAIM\b\W*(?:facts?\W+)?(S?\d+\.\d+)\S*\s*(.*)$", raw)
            if not m:                                    # the claim in words: the claim fact that says it
                own = set(re.findall(r"[a-z0-9]{3,}", raw.lower()))
                near = {sid: len(own & set(re.findall(r"[a-z0-9]{3,}", f"{f['subject']} {f['statement']} {f['context']}".lower())))
                        for sid, f in self.ids.items() if f["type"] in ("claim", "result", "observation")}
                sid = max(near, key=near.get, default=None)
                if sid is None or near[sid] < 4:
                    self.dropped.append(f"{raw.strip()} (no fact says it)"[:160])
                    out.append("USE -")
                    continue
                m = re.match(r"^()(.*)$", f"{raw.strip()} ")
            else:
                sid = m.group(1)
            f = self.ids.get(sid)
            if f is None:
                self.dropped.append(f"{raw.strip()} (no such fact)"[:160])
                out.append("USE -")
                continue
            by = list(dict.fromkeys(refs(m.group(2))))
            if sid in claimed:                           # told twice: what the second line adds supports the one claim
                out += [*(f"L SUPPORTS {r} {claimed[sid]} @{sid}" for r in by), f"USE {claimed[sid]}"]
                continue
            n += 1
            claimed[sid] = f"claim/c{n}"
            kind = next((k for k in CLAIM_KINDS if re.search(rf"\b{k}\b", m.group(2))), "finding")
            said = ": ".join(x for x in (f["subject"], f["statement"]) if x) + (f" = {f['value']} {f['unit'] or ''}".rstrip() if f["value"] else "")
            said += f" ({f['context']})" if f["context"] else ""
            said = said.replace('"', "'").replace(";", ",").replace(" | ", ", ")
            sure = re.match(r"(shown|suggested|speculated)", f["context"] or "")
            status = {"suggested": "proposed", "speculated": "proposed"}.get(sure.group(1) if sure else "", "supported")
            out.append(f'claim/c{n} Claim @{sid} | name="{said[:70]}"; statement="{said}"; claim_kind={kind}; claim_status={status}')
            out += [f"< SUPPORTS {r} @{sid}" for r in by]
        return "\n".join(out)

    def tidy(self, text: str) -> str:
        """The answer's lines in the form asked for: a record named without its kind gets one, in its links and claims
        too, and a link that names its record itself becomes an ``L`` line."""
        greek = dict(zip("αβγδεζηθκλμµπρσφχψωΔ", "alpha beta gamma delta epsilon zeta eta theta kappa lambda mu mu pi rho sigma phi chi psi omega delta".split()))

        def slug(x: str) -> str:
            return re.sub(r"[^a-z0-9]+", "-", re.sub(r"[+⁺]", "-plus-", "".join(greek.get(c, c) for c in x)).lower()).strip("-")

        def one_slash(m: re.Match) -> str:
            second = re.search(r"->|[+=:]([\w.-]+)/", m.group(2))         # "cu+sample/zn" is two ids, "cu+zno/al2o3" one
            return m.group() if second and (not second[1] or second[1] in kinds) else m.group(1) + m.group(2).replace("/", "-")
        text = two_parts(text)
        kinds = {*OF_KIND, *KINDS.values(), *re.findall(r"(?m)^\W*([a-z][a-z_-]*)/\S+\s+[A-Z]", text)}
        given: dict[str, str] = {}                       # {id: the name it was made of}

        def new_id(kind: str, name: str) -> str:
            """An id for a name, another than that of a different name: Co is not CO."""
            if "{" in name:
                return f"{kind}/" + re.sub(r"[^{},]+", lambda m: slug(m.group()), name)
            rid = base = f"{kind}/{slug(name)}"
            k = 2
            while given.setdefault(rid, name) != name:
                rid, k = f"{base}-{k}", k + 1
            return rid
        labels, edges = self.b0.spec["nodes"], self.b0.spec["edges"]
        ids: dict[str, str] = {}
        rows = []
        for raw in text.splitlines():
            s = raw.strip().strip("`").strip()
            s = re.sub(r"^(?:[-*]|\d+[.)])\s+", "", s)
            s = re.sub(r"^\*\*([^*]+)\*\*", r"\1", s)
            head, bar, rest = s.partition("|")           # "sample/cu-1/foil": an id has one slash, everywhere
            s = re.sub(r"(?<![^\s,;])([a-z][a-z_-]*/)((?:\{[^{}]*\}|[^\s,;@{}])+)", one_slash, head) + bar + rest
            m = re.match(r"^([\w.-]+/[\w.{},-]+)\s+([A-Z][A-Z_]+)\s+([\w.-]+/\S+.*)$", s)
            if m and m.group(2) in edges and m.group(2) not in labels:              # a link written as a sentence
                s = f"L {m.group(2)} {m.group(1)} {m.group(3)}"
            m = re.match(r"^([A-Z]\w+)\s+([\w.-]+/\S+)\s*(?=[@|])", s)
            if m and m.group(1) in labels:               # the label before the id
                s = f"{m.group(2)} {m.group(1)} {s[m.end():]}"
            m = re.match(r"^(([A-Z]\w+)/([^\s@|]+))\s*([^@|<>]*?)\s*(?=[@|])", s)
            if m and m.group(2) in labels:               # the label as the id's kind, a name where the label belongs
                kind = KINDS.get(m.group(2)) or re.sub(r"(?<!^)(?=[A-Z])", "-", m.group(2)).lower()
                rid = new_id(kind, m.group(3))
                ids[m.group(1)] = rid
                ids.setdefault(slug(m.group(1)), rid)
                s = f"{rid} {m.group(2)} {s[m.end():]}"
            m = re.match(r"^([^|@<>]+?)\s+([A-Z][A-Za-z]+)\s*(?=[@|])", s)
            if m and m.group(2) in labels and "/" not in m.group(1) and m.group(1).split()[0] not in ("L", "CLAIM"):
                kind = KINDS.get(m.group(2)) or re.sub(r"(?<!^)(?=[A-Z])", "-", m.group(2)).lower()
                rid = new_id(kind, m.group(1))
                ids[m.group(1)] = rid
                ids.setdefault(slug(m.group(1)), rid)
                s = f"{rid} {s[m.start(2):]}"
            m = re.match(r"^([a-z]+)/([^\s@|]+)([^@|<>]*?)\s*(?=[@|])", s)
            if m and m.group(3).strip() not in labels:   # no label, or one the schema does not have
                label = next((w for w in m.group(3).split() if w in labels), OF_KIND.get(m.group(1)))
                if label in labels:
                    s = f"{m.group(1)}/{m.group(2)} {label} {s[m.end():]}"
            rows.append(s)
        out = []
        for s in rows:
            m = re.match(r"^(?:(\S+)\s+)?([<>])\s*([A-Z_]+)\s+([^@|]+?)\s*(@.*)?$", s)
            if m and m.group(3) in edges:
                names, kind = [], ""
                whole = m.group(4).strip()               # a name may hold an "and" of its own
                for x in [whole] if whole in ids or slug(whole) in ids else re.split(r"\s*,\s*(?![^{}]*\})|\s+(?=\S+/)", listing(whole)):
                    kind = x.split("/")[0] if re.match(r"[\w.-]+/\S", x) else kind if x not in ids and slug(x) not in ids and re.match(ITEM, x) else ""
                    names.append(ids.get(x) or ids.get(slug(x)) or (f"{kind}/{x}" if kind and "/" not in x else x))
                target = " ".join(names)
                at = f" {m.group(5)}" if m.group(5) else ""
                if m.group(1):
                    own = ids.get(m.group(1)) or ids.get(slug(m.group(1)), m.group(1))
                    s = "\n".join(f"L {m.group(3)} " + (f"{own} {t}" if m.group(2) == ">" else f"{t} {own}") + at for t in target.split())
                else:
                    s = f"{m.group(2)} {m.group(3)} {target}{at}"
            elif s.startswith("CLAIM") and ids:
                s = " ".join((ids.get(t) or ids.get(slug(t), t)) if k > 2 else t for k, t in enumerate(s.split()))
            head, bar, rest = s.partition("|")
            group = re.match(r"([a-z]+)/([^\s{}]*)\{([^{}]+)\}(\S*)", head)
            if group and re.search(r'\bname="\{\s*(?:\.\.\.|…)\s*\}"', rest):     # the form copied, not filled in: the names the ids give
                gas = {"ar": "Ar", "he": "He", "ne": "Ne", "kr": "Kr", "xe": "Xe"}
                said_ = [(gas.get(x, x.upper()) if group[1] == "species" and (x in gas or x in FORMULAS) and not group[2] + group[4] else group[2] + x + group[4]) for x in map(str.strip, group[3].split(","))]
                rest = re.sub(r'\bname="\{\s*(?:\.\.\.|…)\s*\}"', lambda _: 'name="{' + ",".join(said_) + '}"', rest)
            if re.search(r'"\s*,\s*[a-z_]+=', rest):       # properties parted by commas
                rest = re.sub(r'(?<=["\w\]])\s*,\s*(?=[a-z_]+\s*=)', "; ", rest)
            if head.count("@") > 1:                      # several citations: the facts among them, in one
                own = re.findall(r"S?\d+\.\d+", " ".join(re.findall(r"@\S+", head)))
                head = re.sub(r"\s*@\s*\S+", "", head).strip() + (f" @{','.join(own[:3])} " if own else " ")
            out.append(head + bar + rest)
        return "\n".join(out)

    @staticmethod
    def name_runs(text: str) -> str:
        """A characterization or test without a name is named by its technique, and by the sample its id ends with; its id
        alone would pass for the name of a sample."""
        named = {m.group(1): m.group(2) for m in re.finditer(r'^(?:catalyst|sample|electrode|material)/(\S+) [A-Z]\w+ .*?\bname="([^"]+)"', text, re.M)}
        out = []
        for s in text.splitlines():
            m = re.match(r"^[a-z]+/([^\s{}]+) (\w+) @[^|]*\|", s)
            how = re.search(r'\btechnique\s*=\s*(?:"([^"]+)"|([^;"]+))', s)
            if m and m.group(2) in RUNS and how and not re.search(r"\bname\s*=", s):
                of = max((k for k in named if m.group(1).endswith("-" + k)), key=len, default=None)
                s += f'; name="{(how.group(1) or how.group(2)).strip()}{", " + named[of] if of else ""}"'
            out.append(s)
        return "\n".join(out)

    def mend(self, text: str) -> str:
        """What code can put right in the records without asking: one link per target, a citation of a fact that is not
        there, a link written from the wrong end or to a record nobody wrote, a claim supported by what it is about."""
        label, lines = {}, []
        for raw in text.splitlines():
            m = re.match(r"^(\S+/\S+)\s+([A-Z]\w*)\b", raw.strip())
            if m:
                for rid, _ in expand(m.group(1)):
                    label.setdefault(rid.lower(), (rid, m.group(2)))
        words = {sid: set(re.findall(r"[a-z0-9]{2,}", f"{f['subject']} {f['statement']} {f['context']}".lower())) for sid, f in self.ids.items()}
        cur = ""
        edges = self.b0.spec["edges"]

        def fits(kind: str, one: tuple, two: tuple) -> bool:
            return one[1] in (edges[kind].get("from") or [one[1]]) and two[1] in (edges[kind].get("to") or [two[1]])

        def cite(line: str) -> str:
            head, bar, rest = line.partition("|")
            ids = [x for x in re.findall(r"(?<![\w.])S?\d+\.\d+(?!\w|\.\d)", " ".join(re.findall(CITED, head))) if self.known_id(x)]
            ids = list(dict.fromkeys(ids))
            if not ids:                                  # the fact that shares most words with the line
                own = set(re.findall(r"[a-z0-9]{2,}", (cur + " " + line).lower()))
                ids = [max(words, key=lambda s: len(words[s] & own) / (4 + len(words[s])))] if words else []
            head = re.sub(CITED, "", head)               # "@6b", a figure, is no fact
            return f"{head.strip()} @{','.join(ids[:3])}" + (f" | {rest.strip()}" if bar else "")
        for raw in text.splitlines():
            s = raw.strip()
            if not s or s.startswith("#"):
                continue
            if re.match(r"^\S+/\S+\s+[A-Z]\w*\b", s):
                cur = s.split()[0]
                lines += [cite(self.enums(x)) for x in each(s, named=True)]
                continue
            m = re.match(r"^(?:USE\s+)?([\w.-]+/[\w.{},-]+):?\s*(?:@\S+)?$", s)
            if m and all(x.lower() in label for x, _ in expand(m.group(1))):       # the links after it are of this record
                cur = m.group(1)
                continue
            if s == "USE -":                             # of a claim left out
                cur = ""
                continue
            if m or s.startswith("USE "):                # of a record nobody wrote: the links after it are of no other
                cur = ""
            kind = next((t for t in s.split() if t in edges), None)
            if not re.match(r"^(?:[<>]|L\b)", s) or kind is None:
                if not s.startswith("L ") and s[0] not in "<>":
                    lines.append(s)
                else:
                    self.dropped.append(f"{s} (no link the schema has)"[:160])
                continue
            at = re.search(CITED, s)
            other: list[str] = []
            named = refs(re.sub(CITED, " ", s.partition("|")[0]), other)
            self.unread(s, [x for x in other if x not in ("L", kind)])
            own = {x.lower() for x, _ in expand(cur)} if cur else set()
            if named and (s[0] == "L" or len(named) > 1 and own and {x.lower() for x, _ in expand(named[0])} <= own):
                one, others, turned = named[0], named[1:], False                  # the line names its own record
            else:
                one, others, turned = cur, named, s[0] == "<"
            pairs = []
            for two in others if one else []:
                both = [(x.lower(), y.lower()) for x, y in self.paired(one, two)]
                gone = sorted({x for xy in both for x in xy if x not in label})
                if gone:
                    self.dropped.append(f"{kind} {one} {two} (not there: {', '.join(gone)})"[:160])
                pairs += [(label[y], label[x]) if turned else (label[x], label[y]) for x, y in both if x in label and y in label]
            pairs = list(dict.fromkeys(pairs))
            if not pairs and not (one and others):
                self.dropped.append(f"{s} (it does not say of which record)"[:160])
            for one, two in pairs:
                how = kind
                if not fits(kind, one, two):
                    if fits(kind, two, one):
                        one, two = two, one
                    elif kind == "SUPPORTS" and two[1] == "Claim" and fits("ABOUT", two, one):
                        how, one, two = "ABOUT", two, one
                    else:
                        self.dropped.append(f"L {kind} {one[0]} {two[0]} (the schema has no such link)"[:160])
                        continue
                lines.append(cite(f"L {how} {one[0]} {two[0]} {at.group() if at else ''}"))
        return "\n".join(self.techniques(lines))

    def enums(self, line: str) -> str:
        """A record line without the words its label does not allow for a property (``other`` where it has that)."""
        head, bar, rest = line.partition(" | ")
        lab = self.b0.spec["nodes"].get(head.split()[1]) or {}
        declared = self.b0._declared(label=head.split()[1]) if lab else {}
        parts: list[str] = []
        for x in split_top(rest, ";"):
            for n, y in enumerate(split_top(x, "|")):    # "|" between two properties parts them as ";" does
                if n and not re.match(r"\s*[a-z_]+\s*=", y):
                    parts[-1] += "|" + y
                else:
                    parts.append(y)
        keep = []
        for part in parts:
            k, eq, v = (x.strip() for x in part.partition("="))
            of = declared.get(k) or {}
            allowed = of.get("enum") or of.get("values")
            if k in (lab.get("fixed") or lab.get("fixes") or {}):
                continue
            if eq and of.get("type") in ("map", "object"):                # words or JSON where values with evidence go
                self.dropped.append(f"{head.split()[0]} {part.strip()}"[:160])
                continue
            if eq and isinstance(allowed, (list, dict)):
                part = f"{k}={self.allowed(head, k, v.strip(chr(34)), allowed) or ''}"
            elif eq and of.get("type") == "list":
                part = f"{k}=[{', '.join(self.choices(head, k, v, of.get('items') or {}))}]"
            if part.endswith(("=", "=[]")):
                continue
            keep.append(part.strip())
        return head + (" | " + "; ".join(x for x in keep if x) if bar else "")

    def allowed(self, head: str, k: str, x: str, words: list | dict) -> str | None:
        """The schema's word for ``x``; else ``other`` or nothing, and ``x`` is listed as left out."""
        got = word_of(x, words)
        if got is None:
            self.dropped.append(f"{head.split()[0]} {k}={x}"[:160])
            got = "other" if "other" in words else None
        return got

    def choices(self, head: str, k: str, v: str, item: dict) -> list[str]:
        """The items of a list, also of one that came as ``list(a, b)``; where the schema names the words a list may hold,
        words parted by commas or "and" are its items."""
        m = re.fullmatch(r"list\((.*)\)", v, re.S) or re.fullmatch(r"\[(.*)\]", v, re.S)
        inner = m.group(1) if m else v
        words = item.get("values")
        if not words:
            got = split_top(inner, ",") if m else [v]
            return [f'"{x}"' if item.get("type") in ("text", "string") and re.fullmatch(r"[-+\d.]+", x) else x for x in got if x]
        out: list[str] = []
        for x in split_top(inner, ",") if m else [v]:
            whole = word_of(x, words)
            for y in [whole] if whole else re.split(r"[,|]|\band\b", x.strip(" \"'")):
                y = self.allowed(head, k, y.strip(" \"'"), words) if y.strip(" \"'") else None
                if y and y not in out:
                    out.append(y)
        return out

    @staticmethod
    def techniques(lines: list[str]) -> list[str]:
        """The record lines with a technique for each characterization no line gives one: what its name calls it."""
        said, called, first = set(), {}, {}
        for n, s in enumerate(lines):
            m = re.match(r"^(\S+/\S+)\s+Characterization\b", s)
            if not m:
                continue
            rest = s.partition("|")[2]
            name = re.search(r'(?:^|[\s;|])name\s*=\s*("[^"]+")', rest)
            for rid in {x.lower() for x, _ in expand(m.group(1))}:
                first.setdefault(rid, n)
                if re.search(r"(?:^|[\s;|])technique\s*=", rest):
                    said.add(rid)
                if name:
                    called.setdefault(rid, name.group(1))
        out = list(lines)
        for n in sorted({n for rid, n in first.items() if rid not in said}):
            rid = next(x for x, at in first.items() if at == n and x not in said)
            out[n] += ("; " if "|" in out[n] else " | ") + f"technique={called.get(rid) or chr(34) + 'not stated' + chr(34)}"
        return out

    def known_id(self, sid: str) -> bool:
        try:
            self.b0.tools.index().span(sid)
            return True
        except (ValueError, KeyError):
            return False

    def trouble(self, text: str) -> list[str]:
        b = Builder(self.folder, self.repo)
        return compile_lines(b, text, self.figures) + missing_required(b, text)

    def drop(self, text: str) -> str:
        """The lines that compile: one bad line costs that line, and a claim that says nothing its record."""
        b = Builder(self.folder, self.repo)
        compile_lines(b, text, self.figures)
        empty = {int(m.group(1)) for p in missing_required(b, text) for m in [re.match(r"line (\d+): claim/", p)] if m}
        self.dropped += [x[:160] for n, x in enumerate(text.splitlines(), 1) if n in empty]
        text = "\n".join("" if n in empty else x for n, x in enumerate(text.splitlines(), 1))
        for _ in range(6):
            bad = {int(m.group(1)) for p in compile_lines(Builder(self.folder, self.repo), text, self.figures)
                   for m in [re.match(r"line (\d+):", p)] if m}
            if not bad:
                break
            lines = text.splitlines()
            self.dropped += [lines[n - 1][:160] for n in sorted(bad) if 0 < n <= len(lines)]
            text = "\n".join("" if n in bad else x for n, x in enumerate(lines, 1))
        return text

    # ---- the assignment
    def assign(self, text: str) -> list[str]:
        b = Builder(self.folder, self.repo)
        compile_lines(b, text, self.figures)
        labels = sorted({n["label"] for n in b.nodes.values()} - {"Claim", "Variable"})
        shared = None
        lines = []
        for label in labels:
            own = {k for k, d in b._declared(label=label).items()
                   if d.get("type") == "value" or (d.get("type") in ("list", "map")
                                                   and ((d.get("items") or {}).get("type") == "value" or (d.get("type") == "map" and k in ("conditions", "properties", "settings", "outcomes"))))}
            if own:
                lines.append((label, own))
                shared = own if shared is None else shared & own
        props = "\n".join(f"{label}: {', '.join(sorted(own))}" for label, own in lines)
        built = "\n".join(f"{rid.rsplit('/', 2)[-2]}/{rid.rsplit('/', 1)[-1]} {n['label']} | {str(n['props'].get('name', ''))[:80]}"
                          for rid, n in b.nodes.items() if n["label"] not in ("Claim", "Variable"))
        numeric = [sid for sid, f in self.ids.items() if f["type"] not in ("claim", "definition")
                   and re.search(r"\d", f"{f['value'] or ''} {f['context'] if f['type'] != 'material' else ''}")]
        self.numeric = numeric
        head = ("# The records\n\n" + built + "\n\n# The value properties of each label\n\n" + props
                + kinds_card(b.spec).split(". A result value")[0] + ".")
        parts = [numeric[i:i + PART] for i in range(0, max(1, len(numeric)), PART)]
        jobs = []
        for k, part in enumerate(parts):
            shown = "\n".join(f"{numeric.index(sid) + 1} {'(another work) ' if self.ids[sid]['cited'] else ''}{self.line_of(sid)}" for sid in part)
            if shown:
                jobs.append((f"assign{k + 1}", "# The facts\n\n" + shown))
        curves = list(self.series)
        plots: dict[str, tuple[list[str], bool]] = {}    # {call: its series, whether it has the tables}
        for k in range(0, max(1, len(curves)), CURVES):  # the tables go with the first
            some = self.plotted(curves[k:k + CURVES], tables=not k)
            if curves or "\n  row " in some:
                jobs.append((f"assign_plots{k // CURVES + 1 if k else ''}", some))
                plots[jobs[-1][0]] = (curves[k:k + CURVES], "\n  row " in some)

        def one(job):
            return self.ask(job[0], "", model=self.placer, messages=[{"role": "system", "content": ASSIGN + "\n\n" + head},
                                                  {"role": "user", "content": job[1] + "\n\n# Now the lines\n\n" + (
                                                   "This message has no numbered facts, only series and tables. Write a line for every one of: "
                                                   + ", ".join(re.findall(r"(?m)^(\S+:s\d+) ", job[1])) + "".join(f"; the columns of {t}" for t in re.findall(r"(?m)^(tab\w+): ", job[1]))
                                                   + ". Series of one figure with the same record, key and about share a line. "
                                                   if job[0].startswith("assign_plots") else "") + "`<facts> <record> <property> "
                                                   "<key> <about>`, with ` = <number> <unit>` where a fact prints several. Use only records of the "
                                                   "list. A fact that fits none gets no line. Start with the first line; no word of explanation."}])
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(self.workers) as pool:
            got = list(pool.map(lambda j: self._tried(one, j), jobs))
        again = []                                       # a call that failed is asked again in halves
        for j, g in zip(jobs, got):
            if isinstance(g, CallFailed) and j[0] in plots:
                some, tables = plots[j[0]]
                half = (len(some) + 1) // 2
                again += [(f"{j[0]}{c}", self.plotted(x, tables=False)) for c, x in (("a", some[:half]), ("b", some[half:])) if x]
                again += [(f"{j[0]}t", self.plotted([]))] if tables else []
            elif isinstance(g, CallFailed):
                facts = j[1].splitlines()[2:]
                half = (len(facts) + 1) // 2
                again += [(f"{j[0]}{c}", "# The facts\n\n" + "\n".join(x)) for c, x in (("a", facts[:half]), ("b", facts[half:])) if x] or [j]
        with ThreadPoolExecutor(self.workers) as pool:
            more = list(pool.map(lambda j: self._tried(one, j), again))
        self.failures |= {j[0]: str(g) for j, g in zip(again, more) if isinstance(g, CallFailed)}
        got = [g for g in got + more if not isinstance(g, CallFailed)]
        self.values(text, got)                           # what no line took goes back once, on its own
        series = [x for x in self.series if x not in self.taken]
        open_ = self.unplaced(numeric)
        for sid in numeric:                              # a fact no line took, though its number stands elsewhere too
            f = self.ids[sid]
            if sid not in self.taken | set(open_) and re.search(r"\d", str(f["value"] or "")) and not f["cited"] \
                    and not (f["type"] in ("material", "limitation") and not f["unit"]):
                open_[sid] = [str(f["value"])]
        rest = [("", series[k:k + CURVES]) for k in range(0, len(series), CURVES)]
        if open_ and (series or len(open_) > 5):
            rest += [(k, []) for k in range(0, len(open_), PART)]
        told = ("# Not placed yet\n\nPlace each series, and in each fact each number after `not placed:` with its own line (` = <number> <unit>`); "
                "skip a number that is no quantity of the work (an address, a date, a label).\n\n")
        again = [(f"assign_rest{n or ''}", told + (self.plotted(some, tables=False) if some else "# The facts\n\n" + "\n".join(
            f"{numeric.index(sid) + 1} {self.line_of(sid)} || not placed: {', '.join(xs)}" for sid, xs in list(open_.items())[at:at + PART])))
            for n, (at, some) in enumerate(rest)]
        with ThreadPoolExecutor(self.workers) as pool:
            for j, more in zip(again, pool.map(lambda j: self._tried(one, j), again)):
                if isinstance(more, CallFailed):
                    self.failures[j[0]] = str(more)
                else:
                    got.append(more)
        return got

    def review(self, text: str) -> None:
        """A model reads each value beside its fact, and what it finds misplaced goes where it says (``self.told``)."""
        b = Builder(self.folder, self.repo)
        compile_lines(b, text, self.figures)
        built = "\n".join(f"{rid.rsplit('/', 2)[-2]}/{rid.rsplit('/', 1)[-1]} {n['label']} | {str(n['props'].get('name', ''))[:80]}"
                          for rid, n in b.nodes.items() if n["label"] not in ("Claim", "Variable"))
        items = list(self.put.items())

        def one(job):
            """What the review says of the items from ``k``; a call that failed is asked again in halves."""
            k, size, name = job
            part = items[k:k + size]
            shown = "\n\n".join(f"{n}. {x}" for n, (_, x) in enumerate(part, 1))
            got = self._tried(lambda _: self.ask(name, "", model=self.reviewer, messages=[
                {"role": "system", "content": REVIEW + "\n\n# The records\n\n" + built}, {"role": "user", "content": "# The items\n\n" + shown
                 + "\n\n# Now the lines, for the false ones only"}]), None)
            if isinstance(got, CallFailed):
                if size == REVIEWED and len(part) > 1:
                    half = (len(part) + 1) // 2
                    return one((k, half, name + "a")) + one((k + half, len(part) - half, name + "b"))
                self.failures[name] = str(got)
                return []
            self.reviewed += len(part)
            return [(part, got)]
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(self.workers) as pool:
            jobs = [(k, REVIEWED, f"review{k // REVIEWED + 1}") for k in range(0, len(items), REVIEWED)]
            for part, got in (x for answers in pool.map(one, jobs) for x in answers):
                for m in re.finditer(r"^\W*(\d+)\W*\s(?:->|→)?\s*(none\b|new [^`\n]+|as [^`\n]+|[\w.-]+/[\w.-]+)", got, re.M):
                    if 0 < int(m.group(1)) <= len(part):
                        self.told[part[int(m.group(1)) - 1][0]] = m.group(2).strip().strip("`")

    def unplaced(self, numeric: list[str]) -> dict[str, list[str]]:
        """The numbers the facts print that no line placed, each with the first fact that prints it."""
        cited = sum(bool(self.ids[s]["cited"]) for s in numeric)
        review = cited > 0.5 * len(numeric)              # a review reports what others measured
        cells = {str(f["value"]) for f in self.rec["facts"] if "table" in f}
        seen = {x for v in list(self.placed) + list(cells) for _, _, xs in numbers(v) for x in map(abs, xs)}
        out: dict[str, list[str]] = {}
        for sid in numeric:
            f = self.ids[sid]
            if f["type"] in ("material", "limitation") and not f["unit"] or f["cited"] and not review:
                continue
            text = LABELS.sub(" ", f"{f['value'] or ''} {f['unit'] or ''}; {f['context'] or ''}")
            for a, z, xs in numbers(text):
                xs = {abs(x) for x in xs}
                if not xs & seen and not re.match(r"[A-Za-z₀-₉]", text[z:z + 1]) and not re.search(r"[A-Za-z(]$", text[:a]):
                    out.setdefault(sid, []).append(text[a:z])
                    seen |= xs
        return out

    def values(self, text: str, answers: list[str]) -> str:
        """The assignment as lines (module docstring)."""
        from . import quantities
        b = Builder(self.folder, self.repo)
        compile_lines(b, text, self.figures)
        contracts = quantities.contracts(b.spec)
        made: dict[str, str] = {}
        used: dict[tuple, int] = {}
        heads, body, rec_ids = [], [], []
        self.taken: set[str] = set()
        self.main: set[str] = set()                      # the facts whose own value, not only a condition of it, was placed
        self.cells: set[str] = set()                     # the table cells a line took
        self.unprinted: list[str] = []
        self.unknown: list[str] = []                     # lines that name a record there is not
        self.placed: list[str] = []
        self.put: dict[tuple, str] = {}                  # {(assignment line, fact): the fact and where its value went}

        def fits(kind: str, unit: str | None) -> bool:
            if contracts is None or kind not in contracts.kinds:
                return False
            vec = contracts.read_unit(unit or "1").vector
            return vec is None or vec in contracts.kinds[kind]["dimensions"]

        def variable(key: str, unit: str | None, name: str) -> tuple[str, str | None]:
            kind = key if fits(key, unit) else next((k for k in GENERAL if unit and fits(k, unit)
                                                     and contracts.read_unit(unit).vector is not None), "ratio" if not unit and fits("ratio", None) else None)
            vid = "var/" + (key if kind == key else f"{key}-{kind or 'other'}").replace("_", "-")[:60].strip("-")
            if vid not in made and b.rid(vid) not in b.nodes:
                made[vid] = kind or ""             # a quantity the schema has no contract for is named as stated, unchecked
                stated = kind or ("other" if contracts is not None and key in contracts.kinds else key)
                heads.append(f'{vid} Variable @{at} | name="{name}"; scale=quantitative; quantity_kind={stated}')
            return vid, kind

        def about_of(about: str, key: str, kind: str | None) -> str:
            if about and b.rid(about) in b.nodes:
                return f"target={about}"
            return ""

        def key_of(x: str) -> str:
            k = re.sub(r"[^a-z0-9]+", "_", x.lower()).strip("_")
            k = {"yield": "product_yield", "tof": "turnover_frequency", "ton": "turnover_number", "potential": "electrode_potential"}.get(k, k)
            return k if re.match(r"[a-z]", k) else f"k_{k}" if k else ""

        def named(key: str, unit: str | None, statement: str, about: str = "", main: bool = True) -> str:
            """The key, unless the unit says it cannot be (a value in volts is no flow rate and no cell type) or nothing in
            the fact says it."""
            known = contracts is not None and key in contracts.kinds
            sure = [w for w in key.split("_") if len(w) > 2 and w not in UNLIKE] or [w for w in key.split("_") if len(w) > 2]
            said_there = known or any(w[:5] in about.lower() for w in sure)
            if key and said_there and not (known and unit and not fits(key, unit)) and not (unit and re.search(r"_(?:type|name|kind|id)$", key)):
                return key
            other = key_of(statement)[:40] if main else ""   # a number in the context is not what the fact states
            if contracts is not None and unit and any(other.startswith(k) and not fits(k, unit) for k in contracts.kinds if len(k) > 5):
                other = ""
            if other and other != key and not (contracts is not None and other in contracts.kinds and unit and not fits(other, unit)):
                return other
            return next((k for k in GENERAL if unit and fits(k, unit) and contracts.read_unit(unit).vector is not None), other or (key if main else "setting"))

        def unique(rid: str, prop: str, key: str) -> str:
            n = used[rid, "", key] = used.get((rid, "", key), 0) + 1
            return key if n == 1 else f"{key}_{n}"
        first = next(iter(self.ids), "1.1")
        prefix = b.rid("x/y")[:-3]
        homes = Homes(b.nodes, [(k["type"], k["source"], k["target"]) for k in b.links], self.rec["names"],
                      lambda i: i[len(prefix):] if i.startswith(prefix) else i, b.spec["edges"])
        homes.kept = {k: tuple(v.get("required") or ()) for k, v in b.spec["nodes"].items()}
        homes.tie_named()
        heads.extend(x.replace("{at}", first) for x in homes.lines)
        meaning = {}
        for x in self.rec["names"]:                      # what the source's abbreviations stand for
            short, _, what = x.partition("|")
            homes.spelled[words(short)] = short.strip()
            meaning[short.strip().lower()] = what.split("|")[0].strip()

        def real(x: str) -> bool:
            return contracts is not None and contracts.read_unit(x).vector is not None

        def home(rid: str, f: dict, at: str) -> str | None:
            """The record of the fact's own sample, condition or thing (:mod:`scale.factplace`), its new lines written."""
            n = len(homes.lines)
            if whose and b.nodes[b.rid(rid)]["label"] in RUNS and homes.subject(f) is None and not TREATED.search(f["subject"]) and homes.things.get(b.rid(whose)):
                f = {**f, "subject": str(b.nodes[b.rid(whose)]["props"]["name"])}      # the sample the line says, where the fact is of a group
            got = homes.home(b.rid(rid), f)
            heads.extend(x.replace("{at}", at) for x in homes.lines[n:])
            return got and homes.short(got)

        def material(name: str, at: str) -> str:
            """The record of a thing nobody wrote one for."""
            to = "material/" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60]
            if b.rid(to) not in b.nodes:
                name = name.replace('"', "'")
                b.nodes[b.rid(to)] = {"label": "Material", "props": {"name": name}}
                heads.append(f'{to} Material @{at} | name="{name}"')
            return to

        def sent(to: str | None, told: str | None, at: str, f: dict) -> str | None:
            """Where the review sends a value put on ``to``; None for nowhere."""
            if told == "none":
                return None
            mine = homes.subject(f) if to else None      # a value on its own sample's record goes to no other sample's
            if mine and told and mine in homes.own(b.rid(to)) and not told.startswith("as "):
                there = {words(told[4:])} if told.startswith("new ") else homes.own(b.rid(told)) if b.rid(told) in b.nodes else set()
                if there and not any(set(mine) <= set(o) for o in there):
                    return to
            if told and told.startswith("new ") and to and b.nodes[b.rid(to)]["label"] not in RUNS:
                known = homes.of.get(bare(told[4:]))
                return homes.short(known[0]) if known else material(told[4:].strip(), at)
            if told and told.startswith("new "):
                x = words(told[4:])[:8]
                if x and to:
                    homes.spelled.setdefault(x, told[4:].strip())
                    n = len(homes.lines)
                    near = homes.reference(b.rid(to), told[4:].strip()) or homes._sibling(b.rid(to), x, homes.own(b.rid(to)), None)
                    heads.extend(y.replace("{at}", at) for y in homes.lines[n:])
                    return homes.short(near)
            elif told and not told.startswith("as ") and b.rid(told) in b.nodes:
                return told
            return to

        def put_on(to: str) -> str:
            """A record as the review reads it: its label, name and links."""
            of = b.nodes[b.rid(to)]
            tied = [f"{t} {b.nodes[y]['props'].get('name', '')}" for t, x, y in homes.links if x == b.rid(to) and y in b.nodes
                    and t not in ("SUPPORTS", "ABOUT", "REPORTED_IN", "PART_OF")][:5]
            return f"PUT ON: {to} {of['label']} \"{of['props'].get('name', '')}\"" + (f" ({'; '.join(tied)})" if tied else "")

        def shown(f: dict) -> str:
            said_ = "; ".join(x for x in (f["subject"], f["statement"], f["context"]) if x)
            return f"FACT: {said_[:300]}" + (f" = {f['value']} {f['unit'] or ''}".rstrip() if f.get("value") else "")

        def reviewed(to: str | None, key: tuple, f: dict, as_: str, at: str) -> str | None:
            """Where a table row or a plotted series goes after its review, and what the review is to read of it."""
            if to is not None:
                self.put.setdefault(key, f"{shown(f)}\n   {put_on(to)} | {as_}")
                to = sent(to, self.told.get(key), at, f)
            return to if to is None or "result_values" in b._declared(label=b.nodes[b.rid(to)]["label"]) else None

        def kind_is_open(declared: dict, prop: str) -> bool:
            """Whether a property takes any quantity, so that the line's key says which."""
            return prop in ("result_values", "conditions", "settings", "outcomes") or (declared.get(prop) or {}).get("type") == "map"

        def label_of(f: dict, number: str, key: str) -> str:
            """The key, unless the fact prints the number under another quantity's name."""
            for part in (str(f["context"] or ""), str(f["value"] or ""), str(f["statement"] or "")):
                said = printed_label(part, number)
                if said:
                    return other_quantity(key, said, meaning.get(said.lower(), "")) or key
            return key
        own_work = set()
        for raw in text.splitlines():
            m = re.match(r"^(\S+/\S+)\s+[A-Z]\w*\s+@([\d.,S]+)", raw)
            if m and not all((self.ids.get(x) or {"cited": False})["cited"] for x in m.group(2).split(",")) and not re.search(r"cited|\bref", raw, re.I):
                own_work |= {rid for rid, _ in expand(m.group(1))}
        for raw in "\n".join(answers).splitlines():
            s, said = raw.strip().strip("`"), None
            if " = " in s and not s.startswith("@"):     # the number meant, of a fact that prints several
                s, _, said = (x.strip() for x in s.partition(" = "))
                s = re.sub(r"(\S+ \S+ \S+ \S+) -$", r"\1", s)
            if s.startswith("@"):
                names = re.findall(r"[\w.-]+/[\w.{},-]+", s)
                rec_ids = [r for r in names if b.rid(r) in b.nodes][:1]
                continue
            while re.match(r"^[^\s/]*\d,\s+[^\s/]*\d[^\s/]*(?:\s|$)", s):     # "2, 3 test/t1": one list of facts
                s = re.sub(r",\s+", ",", s, count=1)
            tok = [t for n, t in enumerate(s.split()) if not (n == 1 and re.fullmatch(r"[A-Z]\*?", t))]
            if len(tok) > 2 and "/" in tok[1] and "/" not in tok[0]:    # the record on the line itself
                rec_ids = [tok[1]] if b.rid(tok[1]) in b.nodes else []
                if not rec_ids and re.match(r"[\d,:.-]+$|\w+:", tok[0]):
                    self.unknown.append(raw.strip()[:120])
                tok = [tok[0], *tok[2:]]
            elif any(b.rid(t) in b.nodes and b.nodes[b.rid(t)]["label"] not in ("ChemicalSpecies", "Material") for t in tok[1:] if "/" in t):
                rec_ids = []                             # it names a record where none belongs: not the last line's
            if len(tok) < 2 or not rec_ids or s.startswith("#"):
                continue
            rid, prop = rec_ids[0], tok[1]
            key = key_of(tok[2]) if len(tok) > 2 and tok[2] != "-" and "/" not in tok[2] else ""
            of_ = [(t, b.nodes[b.rid(t)]["label"]) for t in tok[2:] if "/" in t and b.rid(t) in b.nodes]
            about = next((t for t, lab in of_ if lab in ("ChemicalSpecies", "Material")), "")      # by its label, whatever its id's kind
            whose = next((t for t, lab in of_ if lab in TESTED and lab != "Material"), "")
            declared = b._declared(label=b.nodes[b.rid(rid)]["label"])
            which = re.findall(r"tab\w+:[\d.,]+:\d+", tok[0]) + series_named(tok[0])
            for a, z in re.findall(r"(?<![\w:.])(\d+)(?:-(\d+))?(?![\w:.])", tok[0]) if ":" not in tok[0] else []:
                which += [self.numeric[n - 1] for n in range(int(a), int(z or a) + 1) if 0 < n <= len(self.numeric)]
            named_ = [str(v) for v in (b.nodes[b.rid(about)]["props"].get("name"), b.nodes[b.rid(about)]["props"].get("formula"),
                                       about.split("/")[1]) if v] if about and b.rid(about) in b.nodes else []
            line_says = key, prop, about, said
            for one in which:
                at = first
                key, prop, about, said = line_says       # what one fact changes is not the next one's
                if one.startswith("tab"):
                    t, rows, col = one.split(":")
                    if "result_values" not in declared:
                        continue
                    cells = [f for f in self.rec["facts"] if f.get("table", "").startswith(t + ":") and f["table"].endswith(f":{col}")]
                    if not cells:
                        continue
                    k = key or "value"
                    spans = [(re.findall(r"\d+", x) * 2)[:2] for x in rows.split(",") if re.search(r"\d", x)]
                    have = sorted(n for f in cells for n in [int(f["table"].split(":")[1])] if any(int(a) <= n <= int(z) for a, z in spans)
                                  and re.search(r"\d", str(f["value"] or "")) and len(several(f["value"])) < 2
                                  and not (f["cited"] and rid in own_work))      # another work's row is none of this one's
                    if not have:
                        continue
                    of_row = {int(f["table"].split(":")[1]): f for f in cells}
                    extra = f" target={about}" if named_ and any(about_said(named_, shown(f), meaning) for f in cells) else ""
                    by_home: dict[tuple, list[int]] = {}
                    for n in have:                       # one column can hold several units, so several quantities
                        to = home(rid, of_row[n], at)
                        to = reviewed(to, (t, n, rid), of_row[n], k, at)     # once for a row and a record, whatever the column
                        if to is not None:               # a cell of a thing without a record is listed
                            by_home.setdefault((to, of_row[n]["unit"]), []).append(n)
                    for (to, unit), ns in by_home.items():
                        wrong = contracts is not None and k in contracts.kinds and unit and not fits(k, unit)
                        own = named(k, unit, of_row[ns[0]]["statement"]) if wrong else k
                        vid, kind = variable(own, unit, own.replace("_", " "))
                        body.append(f"TABLE {t}:{','.join(map(str, ns))} -> {to}.result_values | {col}={vid} {unit or '1'}{extra if own == k else ''}")
                        self.cells |= {f"{t}:{n}:{col}" for n in ns}
                    if by_home:
                        self.taken.add(one)
                    continue
                f = self.series.get(one) or self.ids.get(one)
                if f is None:
                    continue
                if one in self.series:
                    if "result_values" not in declared:
                        continue
                    k = key or key_of(f["statement"]) or "value"
                    if named_ and not about_said(named_, shown(f), meaning):
                        about = ""
                    vid, kind = variable(k, f["unit"], k.replace("_", " "))
                    if kind and one in self.taken:
                        continue
                    to = home(rid, f, at)
                    to = reviewed(to, (raw, one), f, k, at)
                    if to is None:
                        continue
                    fields = [f"variable={vid}", f"unit={f['unit'] or '1'}", f'x="{f["x"]}"', f'x_unit="{f["x_unit"] or "1"}"',
                              'note="' + "; ".join(x for x in (f["subject"], f["statement"], f["context"]) if x).replace('"', "'").replace("|", "/")[:NOTE] + '"',
                              about_of(about, k, kind)]
                    body.append(f"SERIES {one} -> {to}.result_values | " + "; ".join(x for x in fields if x))
                    self.taken.add(one)
                    continue
                whole = f
                if re.search(r"\baxis\b.*\b(?:range|limits?|scale)\b|\b(?:range|limits?) of the .*axis\b", f["statement"] or "", re.I):
                    continue                             # how far a plot's axis goes is no result
                if about and re.search(r"(?<![A-Za-z])Co(?![A-Za-z])", self.line_of(one)) and about.split("/")[1] == "co" \
                        and not re.search(r"(?<![A-Za-z])CO(?![A-Za-z])", self.line_of(one)):
                    about = ""                           # cobalt, not carbon monoxide
                if named_ and not about_said(named_, self.line_of(one), meaning):
                    about = ""                           # a band or a row is not a species' because the line says so
                if re.fullmatch(r"(?:the |this )?(?:figure|plot|panel|image|legend)s?", (f["subject"] or "").strip(), re.I) and not f["unit"]:
                    continue                             # what a figure looks like is no value of the work
                if re.search(r"\berror bars?$", (f["subject"] or "").strip(), re.I) or re.search(r"^(?:[\w-]+ )?error bars?\b|\((?![^()]*\b(?:with|no|without|excluding|including)\b)[^()]*\berror bars?\)$", f["statement"] or "", re.I):
                    key, prop = "error_bar", "result_values" if "result_values" in declared else prop
                if of_scale_bar(f, said):
                    key, prop = "scale_bar", "conditions" if "conditions" in declared else prop
                if f["cited"] and rid in own_work:       # another work's value on a record of this one
                    continue
                if said is None and len(several(f["value"])) > 1:   # which of its numbers: the one beside what the line is about
                    said = beside(f["value"], [str(b.nodes[b.rid(about)]["props"].get("name", "")), about.split("/")[-1]]) if about and b.rid(about) in b.nodes else None
                    if said is None:
                        continue
                if said:
                    said = said.split(" = ")[0]
                    m = re.match(r"((?:~|>=|<=|>|<)?\s*[-−+]?\d[\d.,]*(?:[ \u2009\u202f]\d{3}(?!\d)[\d.]*)*(?:e[-+]?\d+|\s*[×x]\s*10(?:\^?\{?[-−+]?\d+\}?|[⁻⁺]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+)|(?<=10)(?:\^\{?[-−+]?\d+\}?|[⁻⁺]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+))?(?:\s*(?:±|\.\.|–|-|to)\s*[-−+]?\d[\d.,]*)?)\s*(.*)$", said)
                    if not m or not re.search(rf"(?<![\d.]){re.escape(re.findall(r'[0-9][0-9.,]*', m.group(1))[0].rstrip('.,'))}(?!\d)",
                                              f"{f['subject']} {f['statement']} {f['value']} {f['unit']} {f['context']}"):
                        self.unprinted.append(raw.strip()[:120])
                        continue
                    first_ = re.findall(r"\d[\d.,]*", m.group(1))[0].rstrip(".,")
                    if not any(prints(f[k], first_) for k in ("subject", "statement", "value", "unit", "context")) and re.search(rf"[A-Z][a-z]?[-−]{re.escape(first_)}[A-Z]", self.line_of(one)):
                        self.unprinted.append(raw.strip()[:120])   # the 7 of "Cu-7C"
                        continue
                    num_said = m.group(1).strip()
                    if ":" not in said and re.search(rf"(?<![\d.])(?:\d+:{re.escape(num_said)}|{re.escape(num_said)}:\d)(?!\d)",
                                                     f"{f['value']} {f['context']}") and "ratio" not in f"{key} {prop}":
                        self.unprinted.append(raw.strip()[:120])   # one side of a ratio is no value
                        continue
                    if re.search(rf"\b(?:replaces|instead of|rather than|not)(?: the)?(?: earlier| first)?(?: values?)?(?: of)?(?: about| near)? {re.escape(num_said)}(?![\d.]*\d)",
                                 f"{f['value']}; {f['context']}; {f['statement']}"):
                        self.unprinted.append(raw.strip()[:120])   # a reading the record itself corrects
                        continue
                    spread = re.search(rf"([-−]?\d[\d.]*)\s*±\s*{re.escape(num_said)}(?![\d.]*\d)", str(f["value"]))
                    if spread:                           # the uncertainty of a value is not the value
                        num_said = spread.group()
                    sign = re.search(rf"([<>≤≥~≈])\s*{re.escape(num_said)}(?!\d)", f"{f['value']}; {f['context']}")
                    if sign and num_said[0].isdigit():   # "<10" is not 10
                        num_said = {"≤": "<=", "≥": ">=", "≈": "~"}.get(sign.group(1), sign.group(1)) + num_said
                    num_said = bounded(f, num_said) + num_said      # "below 10" neither
                    for a, z in several(f["value"]):     # one end of a range is not the value
                        part = as_range(str(f["value"]))[a:z].strip()
                        if num_said[:1] == "~" and re.match(rf"{re.escape(num_said[1:])}\s*(?:\.\.|–|—|-|to)\s*(?:~|≈)?\d", part):
                            num_said = num_said[1:]      # "~140-165" is a range too
                        if part != num_said and part.startswith(num_said) and re.match(r"\s*(?:\.\.|–|—|-|to|±)\s*(?:about |~|≈)?\d", part[len(num_said):]):
                            num_said = part
                        elif part != num_said and re.search(rf"\d\s*(?:\.\.|–|—|-|to)\s*(?:about |~|≈)?{re.escape(num_said)}$", part):
                            num_said = part
                    if re.fullmatch(r"\d[\d.]*", num_said) and sum(len(prints(f[k], num_said)) for k in ("value", "statement", "context")) == 1:
                        num_said = within_range(f["statement"], num_said) or within_range(f["context"], num_said) or num_said
                    unit_ = own_unit(f, m.group(1).strip(), m.group(2).strip().strip("`") or None, real)
                    if unit_ == "":                   # which of the cell's units is this number's, nothing says
                        self.unprinted.append(raw.strip()[:120])
                        continue
                    of_value = bool(prints(whole["value"], num_said) or num_said in str(whole["value"] or "") and ".." in num_said) and not (
                        unit_ and whole["unit"] and plain(unit_) != plain(whole["unit"]) and plain(unit_) not in plain(whole["unit"]))
                    aside = "" if of_value else beside_the_value(whole, num_said, unit_, key if kind_is_open(declared, prop) else prop)
                    f = dict(f, value=num_said, unit=unit_,
                             statement=(key or prop).replace("_", " "))
                elif one in self.main:                   # a fact is one value of one record
                    continue
                at = one
                self.placed.append(str(f["value"] or ""))
                if said and not of_value:   # a number given for another sample, in brackets after it
                    beside_ = printed_beside(f"{whole['statement']}; {whole['context']}", num_said.lstrip("<>=~ "), homes.samples)
                    if beside_:
                        aside = ""                       # it goes to that sample's record, under its own name
                        whole = dict(whole, subject=next((n for i in homes.of.get(beside_, []) for n in [b.nodes[i]["props"]["name"]]),
                                                         homes.spelled.get(beside_) or " ".join(beside_)))
                if said and of_value:
                    of_all = homes.of_several(whole, len(several(whole["value"])))
                    if of_all and not whose and b.nodes[b.rid(rid)]["label"] in RUNS and len(homes.own(b.rid(rid))) == 1:
                        n_ = len(homes.lines)            # which of the samples a number is of, the fact does not say
                        to = homes.short(homes.for_all(b.rid(rid), of_all))
                        heads.extend(x.replace("{at}", at) for x in homes.lines[n_:])
                    else:
                        to = home(rid, whole, at)
                else:
                    to = home(rid, whole, at)
                if to is None and whole["type"] == "material" and whole["subject"]:
                    to = material(whole["subject"], at)      # an amount or grade of a thing nobody wrote a record for
                told_ = self.told.get((raw, one))         # what the review said of this value
                to = sent(to, told_, at, whole)
                if to is None:                           # a value of a thing the graph has no record of
                    continue
                if to != rid:
                    moved = b._declared(label=b.nodes[b.rid(to)]["label"])
                    rid_, declared_, prop_ = to, moved, prop if prop in moved else next((p for p in ("properties", "conditions", "result_values", "settings") if p in moved), None)
                    if prop_ is None:
                        continue
                else:
                    rid_, declared_, prop_ = rid, declared, prop
                num, numeric = _num(f["value"] or "")
                if not num:
                    continue
                d = declared_.get(prop_) or {}
                kind_of, item = d.get("type"), (d.get("items") or {}).get("type")
                wrong_unit = kind_of != "map" and f["unit"] and (not fits(prop_, f["unit"]) if contracts and prop_ in contracts.kinds
                                                                 else re.match(r"(?:pH|pKa)\b", f["unit"]) and "ph" not in prop_ and "pk" not in prop_)
                if wrong_unit and prop_ != "result_values":  # 6.3 µL is no catalyst loading
                    key = ""
                if wrong_unit and prop_ != "result_values" or kind_of == "value" and (rid_, prop_) in used or kind_of not in ("value", "list", "map") or (kind_of == "list" and item != "value"):
                    alt = next((p for p in ("result_values", "conditions", "properties", "settings") if p in declared_), None)
                    if alt is None:
                        continue
                    key, prop_ = key or key_of(prop_), alt
                    kind_of = declared_[alt].get("type")
                unit = f" {f['unit']}" if f["unit"] else " 1"
                val = f"{num}{unit}" if numeric else '"' + f"{num}{unit if f['unit'] else ''}".replace('"', "'") + '"'
                fields = [f'as="{(f["value"] + unit.replace(" 1", "")).strip()}"'.replace(";", ",")] if numeric and (num != f["value"] or ".." in num) else []
                main = not said or of_value   # the fact's value, or a number beside it
                context = f"{whole['context'] or ''}; {whole['statement'] or ''}"
                if not main and prop_ == "result_values" and "conditions" in declared_ and a_condition(context, num_said.lstrip("<>=~ ")):
                    prop_, kind_of = "conditions", "map"     # the setting a result was measured at
                printed_as = None                        # the quantity the fact prints the number under, when it is another
                if said and prop_ not in ("conditions", "settings"):
                    chosen = (key if kind_of == "map" or prop_ == "result_values" else prop_) or key_of(whole["statement"])
                    other = label_of(whole, num_said.lstrip("<>=~ "), chosen)
                    if other != chosen:
                        printed_as = other
                        if kind_of != "map" and prop_ != "result_values" and "result_values" in declared_:
                            prop_, kind_of = "result_values", "list"
                if main and not printed_as and at_quantity(whole["statement"]) and whole["value"]:
                    printed_as = key_of(at_quantity(whole["statement"])) or None
                    if printed_as and kind_of != "map" and "conditions" in declared_:
                        prop_, kind_of = "conditions", "map"
                if main and not printed_as:
                    changed_ = relative((key if kind_of == "map" or prop_ == "result_values" else prop_) or key_of(whole["statement"]), dict(whole, unit=f["unit"]))
                    if changed_:
                        printed_as = changed_
                        if kind_of != "map" and prop_ != "result_values" and "result_values" in declared_:
                            prop_, kind_of = "result_values", "list"
                if said and aside and not printed_as:
                    printed_as = aside                   # a number beside the fact's value is not another value of it
                    if kind_of != "map" and prop_ != "result_values":
                        prop_ = next((x for x in ("conditions", "result_values", "properties") if x in declared_), prop_)
                        kind_of = declared_[prop_].get("type")
                asked = printed_as or (key if kind_of == "map" or prop_ == "result_values" else prop_)
                right = said_kind(asked or "", whole, str(f["unit"] or ""), str(b.nodes[b.rid(rid_)]["props"].get("name", "")))
                if right and right != asked:
                    printed_as = right
                    if kind_of != "map" and prop_ != "result_values" and "result_values" in declared_:
                        prop_, kind_of = "result_values", "list"
                if told_ and told_.startswith("as ") and not (said and aside == "applied_potential" and "overpotential" in told_):
                    printed_as = key_of(told_[3:])[:60] or printed_as
                    if kind_of == "value" or kind_of == "list" and prop_ != "result_values":
                        alt = next((p for p in ("result_values", "conditions", "properties", "settings") if p in declared_), None)
                        if alt:
                            prop_, kind_of = alt, declared_[alt].get("type")
                before_ = earlier_step(self.line_of(one), num_said if said else str(f["value"] or ""),
                                       bool(re.search(r"potential|current|voltage", f"{prop_} {key}"))) if (
                    b.nodes[b.rid(rid_)]["label"] in RUNS and (prop_ == "conditions" or prop_ in SETTINGS or key in SETTINGS)) else None
                if before_ and "conditions" in declared_ and before_ not in str(b.nodes[b.rid(rid_)]["props"].get("name", "")).lower():
                    printed_as = f"{before_}_{(key if kind_of == 'map' or prop_ == 'result_values' else prop_) or 'setting'}"
                    prop_, kind_of = "conditions", "map"     # what the sample went through before is not how it was measured
                key = printed_as or named(key, f["unit"], whole["statement"], f"{whole['subject']} {whole['statement']} {whole['context']}", main) or "value"
                # what the fact says it of, on every value: a record can be wider than one sample, and `time_4` says nothing
                all_ = f"{whole['value'] or ''} {whole['unit'] or ''}".strip() if said and len(several(whole["value"])) > 1 else ""
                told = "; ".join(x for x in (whole["subject"], whole["statement"], whole["context"], f"one of: {all_}" if all_ else "") if x)
                fields.append('note="' + told.replace('"', "'").replace("|", "/")[:NOTE] + '"')
                if kind_of == "value":
                    used[rid_, prop_] = 1
                    line = f".{prop_} = {val} @{at}"
                elif kind_of == "map":
                    line = f".{prop_}.{unique(rid_, prop_, key)} = {val} @{at}"
                else:
                    if not numeric:
                        continue
                    vid, kind = variable(key if prop_ == "result_values" else prop_, f["unit"], (key if prop_ == "result_values" else prop_).replace("_", " "))
                    fields += [f"variable={vid}"] if prop_ == "result_values" else []
                    fields += [x for x in [about_of(about, key if prop_ == "result_values" else prop_, kind)] if x]
                    line = f".{prop_}[{unique(rid_, prop_, key)}] = {val} @{at}"
                body += [f"USE {rid_}", line + (" | " + "; ".join(fields) if fields else "")]
                self.put[raw, one] = f"FACT: {self.line_of(one)}\n   {put_on(rid_)} | {line.split(' @')[0].lstrip('.')}"
                self.taken.add(one)
                if main:
                    self.main.add(one)
        return "\n".join(heads + body)

    @staticmethod
    def unnamed(b: Builder) -> None:
        """A value of a quantity counted for a species or a reaction, which the fact does not name as one, says so."""
        from . import quantities
        c = quantities.contracts(b.spec)
        narrowed = b.spec.get("context_targets") or {}
        counted: dict[str, set] = {}                     # kind: the labels of what it is counted for
        for k, v in (c.kinds if c else {}).items():
            for e in v["compare_by"]:
                if e["context"] in narrowed:
                    t = narrowed[e["context"]]
                    counted.setdefault(k, set()).update(t["targets"] if isinstance(t, dict) else t)
        for n in b.nodes.values():
            for prop, vals in n["props"].items():
                for v in vals if isinstance(vals, list) else []:
                    if isinstance(v, dict) and "uncertainty" in v:       # a table's "93.1 ± 4.3" says no more
                        v.setdefault("uncertainty_kind", "plus_minus_unspecified")
                    if not isinstance(v, dict) or v.get("unresolved_target"):
                        continue
                    var = b.nodes.get(v.get("variable") or "")
                    kind = var["props"].get("quantity_kind") if var else prop
                    of = b.nodes.get(v.get("target") or "")
                    if kind in counted and (of is None or of["label"] not in counted[kind]):
                        v.pop("target", None)            # a species where a reaction belongs: named in words
                        v["unresolved_target"] = str(of["props"].get("name") or "") if of else "the fact names none"

    def run(self) -> dict:
        self.dropped: list[str] = []
        self.told, self.failures, self.reviewed = {}, {}, 0
        try:
            text = self.records()
        except CallFailed as e:
            return self._summary({"failed": {"records": str(e)}, "written": False})
        answers = self.assign(text)
        self.values(text, answers)
        self.review(text)
        n = len(self.dropped)
        whole = self.drop(text + "\n" + self.values(text, answers))
        (self.work / "graph.lines").write_text(whole, encoding="utf-8")
        b = Builder(self.folder, self.repo)
        compile_lines(b, whole, self.figures)
        missing_required(b, whole)
        self.unnamed(b)
        nodes, links = b.records()
        digit = lambda f: re.search(r"\d", str(f["value"] or ""))  # noqa: E731
        by_words = {self.ids[s].get("table") for s in self.ids if s in self.main}      # a cell a sentence states too
        left = [s for s in self.numeric if s not in self.main and digit(self.ids[s]) and self.ids[s].get("table") not in self.cells]
        shown = {self.ids[s].get("table") for s in left}
        left += [s for s in self.series if s not in self.taken]
        left += [f["table"] for f in self.rec["facts"] if "table" in f and digit(f) and f["table"] not in self.cells | by_words | shown]
        out: dict = {"failed": self.failures, "records": len(nodes), "links": len(links), "dropped_records": self.dropped[:n],
                     "dropped_values": self.dropped[n:], "not_printed": self.unprinted, "unknown_record": self.unknown, "facts": len(self.numeric) + len(self.series), "not_assigned": left,
                     "numbers_not_placed": self.unplaced(self.numeric), "not_matched": self.unmatched,
                     "reviewed": self.reviewed, "moved_by_review": len(self.told), "written": False}
        if not b.problems and nodes:
            b.write()
            out["written"] = True
            out["check_errors"] = curate.check(self.folder, self.repo, derive_links=True).get("errors") or []
        else:
            out["problems"] = b.problems[:20]
        return self._summary(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m scale.factgraph", description=__doc__.split("\n\n")[0])
    ap.add_argument("record", type=Path, help="the folder of a fact record")
    ap.add_argument("--out", type=Path, required=True, help="the graph's folder, made from the record alone")
    ap.add_argument("--model", required=True)
    ap.add_argument("--base-url")
    ap.add_argument("--key-env")
    ap.add_argument("--extra", type=json.loads, default=None, help="extra request fields, JSON")
    ap.add_argument("--assign-model", help="another model for the assignment (default: --model)")
    ap.add_argument("--assign-extra", type=json.loads, default=None, help="extra request fields for it, JSON")
    ap.add_argument("--review-model", help="another model for the review of the placements (default: --model)")
    ap.add_argument("--effort", help="a Claude model's effort")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args(argv)
    rec = json.loads((a.record / "work" / "facts" / "record.json").read_text(encoding="utf-8"))
    rec["facts"] = [factrecord.in_place(f) for f in rec["facts"]]
    key = os.environ.get(a.key_env) if a.key_env else None

    def client(name: str, extra: dict | None) -> Model:  # an answer cut short is an error, never taken as the answer
        return factrecord.client(a.base_url, name, key, extra or {}, a.effort)
    model = client(a.model, a.extra)
    placer = client(a.assign_model or a.model, a.assign_extra or a.extra)
    if not a.out.is_dir():
        factrecord.as_folder(rec, a.out)
    graph = Short(a.out, rec, model, workers=a.workers, placer=placer)
    if a.review_model:
        graph.reviewer = client(a.review_model, a.extra)
    s = graph.run()
    print(json.dumps({**{k: s.get(k) for k in ("records", "links", "written", "facts", "tokens", "failed", "problems")},
                      "check_errors": len(s.get("check_errors") or []), "not_assigned": len(s.get("not_assigned") or []),
                      "not_matched": len(s.get("not_matched") or []), "dropped": len(s.get("dropped_values") or [])}, indent=1))
    return 0 if s["written"] and not s["failed"] else 1        # a failed call: values may be missing or not reviewed


if __name__ == "__main__":
    sys.exit(main())
