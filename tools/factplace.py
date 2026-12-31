"""Whose value is it: the checks code makes on the record a model gave a fact of a fact record (:mod:`scale.factgraph`).

A model that places many facts at once slips in three ways that a name or a printed label shows:

- **another sample**: the fact names one sample and the record is of another (often because the fact's sample has no
  record of that kind). :meth:`Homes.home` gives the record of the same kind for the fact's own sample, made from the
  chosen one when there is none; a property of a thing goes to that thing, or nowhere.
- **another condition**: the record's name holds one potential or temperature and the fact was measured at another.
- **another quantity**: a number printed with its own label ("COCE 81.5 %") filed under a different quantity.
  :func:`printed_label` reads the label, :func:`other_quantity` says whether it contradicts the one chosen.

Nothing is moved on a doubt: a fact of a group, a general name ("the catalyst"), or a label that says nothing decides nothing.
"""
from __future__ import annotations

import re

THINGS = ("Catalyst", "CatalystSample", "Sample", "Material", "Electrode", "Photoelectrode", "CatalystState", "ActiveSite",
          "ChemicalSpecies", "Electrolyte")              # what a value can be a property of
TESTED = ("Catalyst", "CatalystSample", "Sample", "Material", "Electrode", "Photoelectrode", "CatalystState")
RUNS = ("CatalyticTest", "Characterization", "Computation", "Preparation", "Treatment", "Experiment", "Analysis")
GENERIC = set("sample samples catalyst catalysts electrode electrodes material materials powder film the a an of as and on in for with "
              "control prepared fresh pristine bare nanoparticles nanoparticle surface".split())
SAMPLE_WORDS = re.compile(r"catalyst|sample|electrode|material|complex|composite|alloy|oxide|nano|film|powder|photocathode|"
                          r"photoanode|foil|doped|particle|layer|control", re.I)
NO_SAMPLE = re.compile(r"product|reference|hydrogen electrode|potential|efficiency|spectroscop|microscop|technique|method|reactor|"
                       r"\bcell\b|\bgas\b|solvent|electrolyte|\bmodel|current|instrument|reagent|precursor", re.I)
UNLIKE = set("efficiency rate density current energy potential value number ratio total average content amount size area time "
             "share fraction temperature loading selectivity yield conversion concentration volume mass result".split())
NUMBERED = re.compile(r"\b(model|entry|run|experiment|step|stage|site|cell|sample|catalyst|system|case|scenario)s? (?:no\.? ?|#)?(\d{1,3})(?![\d.])", re.I)
TREATED = re.compile(r"(?<![\w-])(?!un|non-|as-|pre|surface|heat|thermal|nafion|ionomer|(?:H2|O2|Ar|N2|CO2|air|He|NH3|steam)-(?:pre)?treated)[\w-]{2,}(?:treated|modified|coated|functionali[sz]ed|capped|decorated)\b", re.I)
ELEMENTS = set("H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd "
               "Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Th U".split())
REFERENCE = re.compile(r"(?<![\w/@.-])((?:[A-Z][a-z]?\d*)+)(?:\s+(foil|powder))?(?=\s+(?:reference|standard)\b|(?<=foil)(?!\s+(?:substrate|electrode|support|current|"
                       r"cathode|anode))|(?<=powder)(?!\s+(?:pattern|diffraction|catalyst|electrode)))(?!\s+(?:reference|standard) (?:electrode|potential|state))")
XAS = re.compile(r"\b(?:XANES|EXAFS|XAFS|XAS|wavelet)\b|[- ]edge\b", re.I)
CALLED = r"(?:\s*(?:catalysts?|samples?|activated|activation|treated|treatment|reduced)\b)"      # what follows the name of a treatment
BEFORE = r"^\s*(?:(?:the|a|an|after|spent|used|fresh|reduced|calcined|activated)\s+){0,3}"          # and all that stands before it
SHOWN = set("reference standard metal metallic bulk commercial spectrum spectra trace map curve line plot data signal label pattern peak main first second third shell "
            "minor major maximum minimum maxima minima feature shoulder edge pre white xanes exafs xafs xas ft wavelet transform the of in for r k l1 l2 l3".split())    # of its picture
UNDER_IT = set("carbon paper cloth foil foam mesh felt fiber fibre glassy gde".split())       # what an electrode is made on
EDGE = re.compile(r"\b([A-Z][a-z]?)[ -](K|L\s?[1-3I]{0,3}(?:,\s?[23])?)[ -]?edge", re.I)
COMPARED = re.compile(r"\b(?:no|not|than|vs|versus|unlike|whereas|while|but|compared|relative|without|except)\b", re.I)
COMPUTED = re.compile(r"\bDFT\b|\btheoretical(?:ly)?\b|\bsimulat|\bcomputed\b|\bfirst[- ]principles\b", re.I)
XAS_ONLY = re.compile(r"\bXANES\b|\bEXAFS\b|\bXAFS\b|\bXAS\b")
CHANGE = re.compile(r"\b(?:increase|improvement|enhancement|decrease|drop|gain|change|decline)s?\b", re.I)
AT = re.compile(r"(?<![\w.])([-−+]?\d+(?:\.\d+)?)\s*(V|°C|K|bar|MPa|mA cm-2|mA cm−2|W|kV|nm)(?![\w/])")


TECHNIQUES = {"ftir": r"FT-?IR|DRIFTS?|infrared", "xps": r"XPS|photoelectron spectro\w+", "xrd": r"XRD|PXRD|diffract\w+",
              "sem": r"(?:FE-?)?SEM|scanning electron micro\w+", "tem": r"(?:HR-?|HR)?S?TEM|HAADF|transmission electron micro\w+",
              "edx": r"ED[SX]|energy.dispersive", "bet": r"BET|physisorption|adsorption.desorption", "dls": r"DLS|dynamic light|hydrodynamic",
              "eis": r"EIS|impedance", "tga": r"TGA?|thermogravi\w+", "nmr": r"\S*NMR|nuclear magnetic", "gc": r"GC(?:-\w+)?|gas chromatogra\w+",
              "uv": r"UV\S*", "xas": r"XANES|EXAFS|XAS|X-ray absorption", "raman": r"Raman", "icp": r"ICP\S*",
              "angle": r"contact angle", "dlc": r"double.layer capacitance|Cdl"}
TECHNIQUES = {k: re.compile(rf"(?<![A-Za-z])(?:{v})(?![A-Za-z])") for k, v in TECHNIQUES.items()}


def techniques(text: str) -> set[str]:
    """The measuring techniques a text names."""
    return {k for k, v in TECHNIQUES.items() if v.search(text or "")}


def words(text: str) -> tuple[str, ...]:
    """A name as its words: "OD-Cu90Zn10(cubes)" -> od, cu90zn10, cubes; subscripts as digits."""
    text = str(text or "").translate(str.maketrans("₀₁₂₃₄₅₆₇₈₉−–—", "0123456789---"))
    text = re.sub(r"(?<![\d.])(\d{1,3})\s?(?::|to|-to-)\s?(\d{1,3})(?![\d.])", r"\1to\2", text)      # 7:1 as 7to1
    return tuple(re.findall(r"[a-z0-9.]*[a-z0-9]|[α-ω]", text.lower()))


def bare(name: str) -> tuple[str, ...]:
    """A name's words without the general ones at its ends ("Cu(cubes) electrode" -> cu, cubes)."""
    w = list(words(name))
    while len(w) > 1 and w[-1] in GENERIC:
        w.pop()
    while len(w) > 1 and w[0] in GENERIC:
        w.pop(0)
    return tuple(w)


def named_in(text: str, names: set[tuple]) -> list[tuple]:
    """The names a text holds, the longest first at each place, without overlaps, in the order of the text."""
    w, out, i = words(text), [], 0
    longest = max(map(len, names), default=0)
    while i < len(w):
        hit = next((w[i:i + n] for n in range(min(longest, len(w) - i), 0, -1) if w[i:i + n] in names), None)
        if hit:
            out.append(hit)
            i += len(hit)
        else:
            i += 1
    return list(dict.fromkeys(out))


def _at(name: str, at: tuple[str, str]) -> str:
    """A record's name with its condition changed, and nothing else that holds the same digits."""
    return AT.sub(lambda m: m.group().replace(at[0], at[1], 1) if m.group(1) == at[0] else m.group(), name)


def _clash(symbol: str, text: str) -> bool:
    """Whether a text has a symbol's letters only as another formula: CO for Co."""
    other = symbol.upper() if re.fullmatch(r"[A-Z][a-z]", symbol) else symbol.capitalize() if re.fullmatch(r"[A-Z]{2}", symbol) else ""
    whole = lambda x: re.search(rf"(?<![A-Za-z]){x}(?![a-z])", text)  # noqa: E731
    return bool(other and whole(other) and not whole(symbol) and not whole(symbol.lower()))


def _name(node: dict) -> str:
    return str(node["props"].get("name") or "")


class Homes:
    """The records of a graph by what they are of (module docstring). ``nodes``: {id: node}; ``links``: (type, source,
    target); ``listed``: the names list of the fact record; ``short``: an id as the lines write it."""

    def __init__(self, nodes: dict, links: list[tuple], listed: list[str], short, edges: dict):
        self.nodes, self.short, self.edges = nodes, short, edges
        self.links = list(links)
        self.things = {rid: bare(n["props"].get("name", "")) for rid, n in nodes.items() if n["label"] in THINGS}
        self.spelled: dict[tuple, str] = {}              # {name: as the source spells it}
        self.of = {}                                     # {name: [the records of that name]}
        for rid, w in self.things.items():
            if w and not set(w) <= GENERIC:
                self.of.setdefault(w, []).append(rid)
        for w, ids in self.of.items():                   # CO is not Co: the gas goes where a material has the same letters
            solid = [i for i in ids if nodes[i]["label"] != "ChemicalSpecies"]
            if solid and any(set(re.findall(r"[A-Za-z]+", _name(nodes[i]))).isdisjoint(t for k in solid for t in re.findall(r"[A-Za-z]+", _name(nodes[k]))) for i in ids if i not in solid):
                self.of[w] = solid
        self.samples = {w for w, ids in self.of.items() if any(nodes[i]["label"] in TESTED for i in ids)}
        for x in listed:
            name, _, what = x.partition("|")
            w = bare(name)
            if w and not set(w) <= GENERIC and SAMPLE_WORDS.search(what.split("|")[0]) and not NO_SAMPLE.search(what.split("|")[0]) and re.search(r"[A-Z0-9]", name):
                self.samples.add(w)
                ids = self.of.get(w, [])                 # the metal Co is listed, the gas CO has the record
                if ids and all(nodes[i]["label"] == "ChemicalSpecies" for i in ids) and any(_clash(t, name) for i in ids for t in re.findall(r"[A-Za-z]+", _name(nodes[i]))):
                    same = [i for i, v in self.things.items() if nodes[i]["label"] != "ChemicalSpecies" and set(w) == set(v) - GENERIC - {"metallic", "metal"}]
                    self.of.pop(w)
                    self.spelled.setdefault(w, name.strip(" `"))
                    if same:
                        self.of[w] = same
        told = [set(w) for w in self.samples]            # the words that tell the samples apart
        self.telling = {x for w in told for x in w if sum(x in o for o in told) < len(told)} - GENERIC
        self.made: dict[tuple, str] = {}
        self.kept: dict[str, tuple] = {}                 # {label: its required words}, set by the caller
        self.beside: set[tuple] = set()                  # reference materials measured beside the samples
        self.lines: list[str] = []
        self.moved = 0

    def own(self, rid: str) -> set[tuple]:
        """The samples a record is of: those its name says and those it is linked with."""
        n = self.nodes[rid]
        out = set(self.named(str(n["props"].get("name") or "")))
        for _, a, b in self.links:
            for one, other in ((a, b), (b, a)):
                if one == rid and other in self.things and self.nodes[other]["label"] in TESTED:
                    out.add(self.things[other])
        return out

    def named(self, text: str) -> list[tuple]:
        """The samples a text names; CO is not Co."""
        return [x for x in named_in(text, self.samples) if not any(
            _clash(t, text) for t in re.findall(r"[A-Za-z]+", next((str(self.nodes[i]["props"].get("name") or "") for i in self.of.get(x, [])), "") or self.spelled.get(x, "")))]

    def tied(self, rid: str) -> bool:
        """Whether a link says what a record is of."""
        return any(a == rid and b in self.nodes and self.nodes[b]["label"] in (*TESTED, "Model", "StructureModel") and t != "DETECTS"
                   for t, a, b in self.links)

    def tie(self, rid: str, x: tuple) -> tuple[str, str] | None:
        """The link that says a record is of a sample: (type, the sample's record)."""
        label = self.nodes[rid]["label"]
        for t in ("USES_CATALYST", "CHARACTERIZES", "EXAMINES"):
            ends = self.edges.get(t) or {}
            for i in self.of.get(x, []) if label in (ends.get("from") or []) else []:
                if self.nodes[i]["label"] in (ends.get("to") or []):
                    return t, i
        return None

    def subject(self, fact: dict) -> tuple | None:
        """The one sample a fact is of, as far as its subject says; None for a group or a thing nobody named."""
        got = self.named(fact["subject"])
        if re.search(r"\b(?:all|both|vs|versus|other|each|every)\b", fact["subject"], re.I) or len(got) > 1:
            return None
        m = TREATED.search(fact["subject"])
        if m and got and not TREATED.search(" ".join(got[0])) and set(got[0]) <= set(words(fact["subject"][m.end():])):
            return None                                  # "thiol-treated Cu" is not Cu
        said = set(words(fact["subject"])) & self.telling
        near = sorted(((len(said & set(w)), -len(set(w) - said), w) for w in self.samples if said and said <= set(w)), reverse=True)
        if near and (not got or len(said) > len(set(got[0]) & self.telling)):   # the sample in other words: "PTFE electrode 3:1"
            best = [w for *score, w in near if tuple(score) == near[0][:2]]
            if len({frozenset(w) for w in best}) > 1:
                return None
            return self._known(best[0])
        return self._known(got[0]) if got else None

    def _known(self, x: tuple) -> tuple:
        """A name as its record has it, when that is the same words in another order."""
        return x if x in self.of else next((w for w in self.of if len(w) == len(x) > 2 and sorted(w) == sorted(x) and not any(t.isdigit() for t in x)), x)

    def _reference(self, rid: str, fact: dict, own: set[tuple]) -> tuple | None:
        """The reference material a fact is of ("Cu foil", "FeO reference") when the measurement's record is not of it."""
        n = self.nodes[rid]
        m = REFERENCE.search(fact["subject"]) if n["label"] in ("Characterization", "Analysis") and own else None
        text = f"{fact['subject']} {fact['statement']} {fact['context'] or ''}"
        rest = words(fact["subject"][:m.start()] + " " + fact["subject"][m.end():]) if m else ()
        if not m or not {w for w in rest if not w.isdigit()} <= SHOWN or re.search(r"[,;/&+]", fact["subject"]) or not m.group(2) and m.group(1) in ("As", "In", "No", "I", "Be", "He"):
            return None                                  # it names something else too: "Fe/CeO2 vs Fe foil", "CuO nanowires on Cu foil"
        if not set(re.findall(r"[A-Z][a-z]?", m.group(1))) <= ELEMENTS or m.group(1).lower() in FORMULAS \
                or not (XAS.search(_name(n)) or re.search(r"\b(?:reference|standard)\b(?! deviation)", text)):
            return None
        shown = f"{m.group(1)} {m.group(2) or ''}".strip()
        x = words(shown)
        said = [set(words(_name(n))), *map(set, own)]
        if any(set(x) <= w or set(bare(shown)) == w - GENERIC for w in said):
            return None
        kind = {"reference", "standard", "powder"}
        x = next((k for k in self.of if k != x and set(k) & kind and set(k) - kind == set(x) - kind), x) if x not in self.of else x     # "FeO reference" is there
        if x not in self.of:                             # its record, so that the new one can be linked to it
            slug, start = "material/" + "-".join(x), rid[:len(rid) - len(self.short(rid))]
            if start + slug not in self.nodes:
                self.nodes[start + slug] = {"label": "Material", "props": {"name": shown}}
                self.lines.append(f'{slug} Material @{{at}} | name="{shown.replace(chr(34), chr(39))}"')
            self.things[start + slug] = x
            self.of[x] = [start + slug]                  # not one of the samples: "Fe/CeO2" is not short for "Fe foil"
        self.beside.add(x)
        return x

    def reference(self, rid: str, name: str) -> str | None:
        """The record like ``rid`` of a reference material somebody names; ``rid`` when it is of that one already."""
        own = self.own(rid)
        if any(o in self.beside and set(o) <= set(words(name)) for o in own):
            return rid
        x = self._reference(rid, {"subject": name, "statement": "", "context": ""}, own)
        return self._sibling(rid, x, own, None, 0.6) if x else None

    def _variant(self, fact: dict, own: set[tuple]) -> tuple | None:
        """The same material after another treatment, when the fact says that one and not the record's: "spent CO2-p
        catalyst" on the record of the H2-p one."""
        text = " ; ".join(str(fact.get(k) or "") for k in ("subject", "statement", "value", "context"))
        subject = set(words(fact["subject"]))
        parts = [x for x in re.split(r"[;|,]", text) if not COMPARED.search(x)]      # "no such marks on Cu-12C" is of another
        head = fact["subject"]

        def marks(a: tuple, b: tuple) -> list[str]:      # what a has and b has not, a gas or a short word with the next one
            out = []
            for k, w in enumerate(a):
                if w in b or w in GENERIC:
                    continue
                if (w in FORMULAS or len(w) < 2) and k + 1 == len(a):
                    return []
                out.append(w + a[k + 1] if w in FORMULAS or len(w) < 2 else w)
            return out

        def told(ms: list[str], where: list[str], after: str = "", before: str = "") -> bool:
            return bool(ms) and all(any(re.search(before + r"(?<![A-Za-z0-9])" + r"[\W_]{0,2}".join(map(re.escape, m)) + r"(?![A-Za-z0-9])" + after, x, re.I)
                                        for x in where) for m in ms)
        found = {}
        for o in own:
            for s in self.samples & set(self.of):
                same = [w for w in s if w in o]
                here, there = marks(o, s), marks(s, o)
                if same and set(same) - GENERIC and set(same) - GENERIC <= subject and here and there and len(here) == len(there) == 1 \
                        and re.search(r"[a-z]", there[0]) and (told(there, [head]) or told(there, parts, CALLED, BEFORE)) and not told(here, [text]):
                    found[frozenset(s)] = s
        return next(iter(found.values())) if len(found) == 1 and next(iter(found.values())) not in own else None

    def _treated(self, rid: str, fact: dict, own: set[tuple]) -> tuple | None:
        """The treated form a fact is of ("hydrophobic-treated Cu") when the record is of the material as it was."""
        m = TREATED.search(fact["subject"])
        base = set(words(fact["subject"][m.end():])) - GENERIC if m else set()
        name = str(self.nodes[rid]["props"].get("name") or "")
        if not base or len(own) != 1 or TREATED.search(name) or re.search(r"\b(?:and|vs|versus|with and without)\b", fact["subject"]):
            return None
        by = [w for w in words(re.sub(r"(?:treated|modified|coated|functionali[sz]ed|capped|decorated)$", "", m.group(), flags=re.I)) if len(w) > 1 or w == "c"]
        by += ["c"] if "carbon" in by else []

        def of_it(s: tuple) -> bool:                     # "Pt-decorated TiO2" is Pt/TiO2, "alkanethiol-treated Cu" Cu-12C-thiol
            rest = set(s) - base - GENERIC
            return base <= set(s) and any(w == t or min(len(w), len(t)) > 3 and (w in t or t in w) for w in by for t in rest)
        o = next(iter(own))
        known = {s for s in self.samples if of_it(s)}
        if not base <= set(o) or o in known or set(o) - base - GENERIC - UNDER_IT:
            return None
        if known:
            return next(iter(known)) if len(known) == 1 else None
        x = words(fact["subject"])[:8]
        if x in own:
            return None
        self.spelled.setdefault(x, " ".join(fact["subject"].split()[:8]))
        return x

    def _edge(self, rid: str, fact: dict) -> str:
        """The record of the absorption edge a fact says, when the chosen one is of another edge."""
        n = self.nodes[rid]
        read = lambda t: {(a.capitalize(), re.sub(r"\W", "", b).upper()) for a, b in EDGE.findall(t or "")} | {       # noqa: E731
            (a, re.sub(r"\W", "", b).upper()) for a, b in re.findall(r"\b([A-Z][a-z]?)(?: and |, |/)[A-Z][a-z]? (K|L\d?)[- ]edge", t or "")}
        mine, theirs = read(n["props"].get("name")), read(" ; ".join((fact["subject"], fact["statement"], fact["context"] or "")))
        if re.search(r"calibrat|energy scale|\bE0\b.*\bfoil", " ".join((fact["statement"], fact["context"] or "")), re.I):
            return rid                                   # the edge the energy was set by, not the one measured
        of = REFERENCE.search(fact["subject"])           # a foil is measured at its own element's edge
        if not theirs and mine and of and re.fullmatch(r"[A-Z][a-z]?", of.group(1) or "") and of.group(1) not in {a for a, _ in mine}:
            theirs = next((e for m in self.nodes.values() if m["label"] in (n["label"], "Characterization") for e in [read(m["props"].get("name"))]
                           if {a for a, _ in e} == {of.group(1)}), set())
        if len(theirs) != 1 or not mine or theirs & mine or {a for a, _ in theirs} == {a for a, _ in mine}:
            return rid
        x = self.subject(fact)
        kinds = {n["label"], "Characterization"} if n["label"] == "Analysis" else {n["label"]}
        same = [i for i, m in self.nodes.items() if m["label"] in kinds and read(m["props"].get("name")) == theirs]
        best = max(same, key=lambda i: (bool(x and x in self.own(i)), len(self.own(i) & self.own(rid)),
                                        len(self._rest(_name(self.nodes[i]), set()) & self._rest(_name(n), set()))), default=None)
        if best is None or not of and self.own(rid) and not self.own(best) & ({x} if x else self.own(rid)):
            return rid                                   # that edge was measured on another sample only
        self.moved += 1
        return best

    def _group(self, rid: str, fact: dict, own: set[tuple]) -> tuple | None:
        """The fact's subject when it is a blank or all samples and the record is of one real sample."""
        blank = r"\b(?:without|blank|empty|unfilled|no (?:catalyst|packing|filling))\b"
        name = f"{self.nodes[rid]['props'].get('name', '')} {' '.join(' '.join(o) for o in own)}"
        if re.search(blank, fact["subject"], re.I):
            return None if re.search(blank, name, re.I) or not own else words(fact["subject"])[:8]
        said = re.sub(r"\s*\([^()]*\)\s*$", "", fact["subject"].strip())
        if (re.match(r"(?:all|both|each|every)\b", said, re.I) or re.match(r"(?:bimetallic|monometallic|control|other|[\w/]+-(?:containing|free)) .*(?:catalysts|samples|electrodes)$",
                                                                       said, re.I) and not named_in(said, self.samples)) \
                and len(own) == 1 and len(self.samples) > 1:
            return words(said)[:8]
        return None

    def home(self, rid: str, fact: dict) -> str | None:
        """The record a fact chosen for ``rid`` belongs to; None when it is no value of that thing and has no other."""
        n = self.nodes[rid]
        if re.fullmatch(r"row \d+", fact["subject"]) and n["label"] in (*THINGS, "Model"):
            return None                                  # a table row nobody could name: of which thing is not known
        numbered = self._numbered(rid, fact)
        if numbered != rid:
            return numbered
        if n["label"] in THINGS:
            return self._thing(rid, fact)
        if n["label"] in ("CatalyticTest", "Characterization") and COMPUTED.search(f"{fact['statement']} {fact['context'] or ''}"):
            of = {self.subject(fact)} - {None} or self.own(rid)
            calc = [i for i, m in self.nodes.items() if m["label"] == "Computation"]
            best = max(calc, key=lambda i: len(self.own(i) & of), default=None)
            if best and (self.own(best) & of or len(calc) == 1):
                self.moved += 1                          # a computed value is no result of an experiment
                return best
        if n["label"] not in RUNS:
            return rid
        if n["label"] == "Characterization":             # measured by another technique than the record's
            mine = techniques(f"{n['props'].get('name') or ''} {n['props'].get('technique') or ''}")
            theirs = techniques(" ; ".join((fact["subject"], fact["statement"], fact["context"] or "")))
            if mine and theirs and not mine & theirs:
                same = [i for i, m in self.nodes.items() if m["label"] == "Characterization" and theirs
                        & techniques(f"{m['props'].get('name') or ''} {m['props'].get('technique') or ''}")]
                if not same:
                    return None
                x = self.subject(fact)
                self.moved += 1
                rid = next((i for i in same if x and x in self.own(i)), same[0])
                n = self.nodes[rid]
        rid = self._edge(rid, fact)
        n = self.nodes[rid]
        own = self.own(rid)
        other_form = self._reference(rid, fact, own) or self._variant(fact, own) or self._treated(rid, fact, own) or self._before(rid, fact, own)
        if other_form:
            return self._sibling(rid, other_form, own, self._other_condition(rid, fact), 0.6)
        wide = self._group(rid, fact, own)
        if wide:
            self.spelled.setdefault(wide, " ".join(fact["subject"].split()[:8]))
            return self._sibling(rid, wide, own, None)
        x = self._unlisted(fact, own) or self.subject(fact)
        if x is None and n["label"] == "Characterization":   # a molecule or material measured by itself, in the record of a sample
            alone = bare(fact["subject"])
            if alone in self.of and own and not any(set(alone) <= set(o) for o in own):
                x = alone
                self.samples.add(x)
        if x is not None and self._plain(rid, x, fact):
            n0 = {k: self.nodes[rid]["props"].get(k) for k in ("technique",)}
            plain = next((i for i, m in self.nodes.items() if m["label"] == n["label"] and i != rid and m["props"].get("technique") == n0["technique"]
                          and self.own(i) == {x} and not TREATED.search(str(m["props"].get("name") or ""))
                          and self._rest(m["props"].get("name", ""), {x}) & self._rest(TREATED.sub("", n["props"].get("name", "")), {x})), None)
            self.moved += 1
            key = (rid, x, "plain")
            self.made[key] = plain or self.made.get(key) or self._make(rid, x, own | {x}, None)
            return self.made[key]
        other = x is not None and bool(own) and x not in own and (x in self.spelled and x not in self.samples
                                                                  or not any(self._same(x, o) for o in own))
        at = self._other_condition(rid, fact)
        if not other and at is None:
            return rid
        return self._sibling(rid, x if other else None, own, at)

    def _before(self, rid: str, fact: dict, own: set[tuple]) -> tuple | None:
        """The sample as made, when the fact says "fresh" and the record is of the activated or the spent one only."""
        m = re.match(r"\s*(?:the )?(fresh|pristine|as-prepared|as-synthesi[sz]ed|unreacted)\b", fact["subject"], re.I)
        name = " ; ".join([_name(self.nodes[rid]), *(" ".join(o) for o in own)])
        if not m or not re.search(r"\b(?:activated(?! (?:carbon|charcoal|alumina))|spent|used|post|after)\b", name, re.I) or re.search(r"\b(?:fresh|pristine|as-prepared|before|and|vs|versus)\b", _name(self.nodes[rid]), re.I):
            return None
        base = set(words(fact["subject"][m.end():])) - GENERIC
        state = {"activated", "spent", "used", "post", "after", "reduced", "reaction"}      # and nothing else beside the name
        if not base or not own or not all(base < set(o) - GENERIC <= base | state for o in own):
            return None
        x = bare(fact["subject"])
        x = x if x in self.of else words(fact["subject"])[:8]
        self.spelled.setdefault(x, " ".join(fact["subject"].split()[:8]))
        return x

    def tie_named(self) -> None:
        """A run named after one sample and linked only with others gets the link with its own."""
        for rid, n in list(self.nodes.items()):
            if n["label"] not in ("CatalyticTest", "Characterization") or not self.tied(rid):
                continue
            named = [x for x in self.named(_name(n)) if x in self.of]
            linked = {self.things[b] for _, a, b in self.links if a == rid and b in self.things and self.nodes[b]["label"] in TESTED}
            spelled = r"[\W_]*".join(map(re.escape, named[0])) if named else ""
            if named and re.search(rf"\b(?:from|than|vs\.?|versus|without|to)\s+{spelled}(?![A-Za-z0-9])|(?<![A-Za-z0-9]){spelled}[\s-]*(?:derived|based|supported|templated|coated|modified|precursor)", _name(n), re.I):
                continue                                 # what the sample was made from, or is compared with
            if len(named) != 1 or not linked or any(self._same(named[0], o) or named[0] == o for o in linked) or any(set(o) & set(named[0]) - GENERIC >= set(named[0]) for o in linked):
                continue
            got = self.tie(rid, named[0])
            if got and (got[0], rid, got[1]) not in self.links and any(t == got[0] and a == rid for t, a, _ in self.links):
                self.links.append((got[0], rid, got[1]))
                self.lines.append(f"L {got[0]} {self.short(rid)} {self.short(got[1])} @{{at}}")

    def of_several(self, fact: dict, count: int) -> list[tuple]:
        """The samples of a fact that lists more numbers than samples and does not say which is whose."""
        got, value = self.named(fact["subject"]), str(fact.get("value") or "")
        left = fact["subject"].lower()
        for x in got:
            left = re.sub(r"[\W_]*".join(map(re.escape, x)), " ", left, count=1)
        if set(words(left)) - GENERIC - {"both"}:        # "BiVO4 coated with NiFe LDH" is one sample
            return []
        if len(got) < 2 or count <= len(got) or not fact.get("unit") or re.search(r"[A-Za-z;:(]", re.sub(r"\band\b|e(?=[-+]?\d)", "", value)):
            return []
        return got

    def for_all(self, rid: str, xs: list[tuple]) -> str:
        """The record like ``rid`` of all the samples a fact names together."""
        own = self.own(rid)
        same = next((i for i, m in self.nodes.items() if m["label"] == self.nodes[rid]["label"] and set(xs) <= self.own(i)
                     and m["props"].get("technique") == self.nodes[rid]["props"].get("technique")
                     and self._rest(_name(m), self.own(i)) & self._rest(_name(self.nodes[rid]), own)), None)
        if same:
            return same
        spell = lambda x: next((_name(self.nodes[i]) for i in self.of.get(x, [])), None) or self.spelled.get(x) or " ".join(x)  # noqa: E731
        x = tuple(w for y in xs for w in y)
        self.spelled.setdefault(x, " and ".join(spell(y) for y in xs))
        new = self._sibling(rid, x, own, None, 2.0)      # a new record always: none is of them all
        for y in xs:
            got = self.tie(new, y)
            if got and (got[0], new, got[1]) not in self.links:
                self.links.append((got[0], new, got[1]))
                self.lines.append(f"L {got[0]} {self.short(new)} {self.short(got[1])} @{{at}}")
        return new

    def _plain(self, rid: str, x: tuple, fact: dict) -> bool:
        """Whether a record is named for the treated form of a sample and the fact is of the sample as it was."""
        name = str(self.nodes[rid]["props"].get("name") or "")
        m = TREATED.search(name)
        return bool(m and set(x) & set(words(name[m.end():])) and not TREATED.search(fact["subject"]) and not re.search(r"\b(?:and|vs|versus|with and without)\b", name)
                    and set(words(fact["subject"])) - GENERIC <= set(x))

    def _unlisted(self, fact: dict, own: set[tuple]) -> tuple | None:
        """The form of a material the record has only in other forms: "CuZn(cubes)" when it is of CuZn(flat)."""
        m = re.fullmatch(r"\s*([^\s()]+)\s*\(([A-Za-z]{3,})\)\s*", fact["subject"])
        if not m:
            return None
        base, form = words(m.group(1)), words(m.group(2))
        forms = [o for o in own if o[:len(base)] == base and len(o) > len(base)]
        if not forms or any(form[0] in o for o in forms):
            return None
        self.spelled.setdefault(base + form, fact["subject"].strip())
        return base + form

    def _numbered(self, rid: str, fact: dict) -> str | None:
        """The record of the fact's own number ("model 5") when the chosen one's name holds another."""
        mine = NUMBERED.findall(str(self.nodes[rid]["props"].get("name") or ""))
        theirs = {(w.lower(), k) for w, k in NUMBERED.findall(f"{fact['subject']}; {fact['statement']}")}
        if len(mine) != 1 or len(theirs) != 1:
            return rid
        (w, k), (w2, k2) = (mine[0][0].lower(), mine[0][1]), next(iter(theirs))
        if w != w2 or k == k2:
            return rid
        return next((i for i, m in self.nodes.items() if m["label"] == self.nodes[rid]["label"]
                     and [(a.lower(), b) for a, b in NUMBERED.findall(str(m["props"].get("name") or ""))] == [(w2, k2)]), None)

    def _same(self, x: tuple, o: tuple) -> bool:
        """One name inside the other, unless both are records of their own."""
        inside = set(x) <= set(o) or set(o) <= set(x)
        short, long = sorted((x, o), key=len)
        apart = len(short) == 1 and self._formula(short[0]) and any(self._formula(w) for w in set(long) - set(short))
        return inside and not (x in self.of and o in self.of) and not (apart and x in self.samples and o in self.samples)

    def _formula(self, word: str) -> bool:
        """Whether a word of a sample's name is a compound: "cus" of "CuS-Bi2S3", not the "NCs" of "Cu2O NCs"."""
        said = {m for w in self.samples for m in re.findall(r"[A-Za-z0-9]+", self.spelled.get(w) or next((_name(self.nodes[i]) for i in self.of.get(w, [])), ""))
                if m.lower() == word}
        return any(re.fullmatch(r"(?:[A-Z][a-z]?\d*){2,}", m) and re.search(r"[a-z]|\d", m) and not re.search(r"[A-Z]s$", m.replace("CuS", ""))
                   and set(re.findall(r"[A-Z][a-z]?", m)) <= ELEMENTS for m in said)

    def _thing(self, rid: str, fact: dict) -> str | None:
        name, said = self.things.get(rid) or (), " ".join((fact["subject"], fact["statement"], fact["context"] or ""))
        letters = re.findall(r"[A-Za-z]+", _name(self.nodes[rid]))
        clash = [t for t in letters if _clash(t, fact["subject"])]
        if clash:                                        # the gas CO is not what "Co" names, nor the metal what "CO" does
            right = [i for i in self.things if i != rid and any(t != c and t.lower() == c.lower() for c in clash for t in re.findall(r"[A-Za-z]+", _name(self.nodes[i])))
                     and not set(words(_name(self.nodes[i]))) - set(words(fact["subject"])) - GENERIC - {"metallic", "metal"}]
            self.moved += bool(right)
            return right[0] if right else None
        core = set(name) - GENERIC - {"metallic", "metal"}
        here = [x for x in named_in(fact["subject"], set(self.of)) if not all(
            any(_clash(t, fact["subject"]) for t in re.findall(r"[A-Za-z]+", _name(self.nodes[i]))) for i in self.of[x])]
        if core and not any(set(x) > core for x in here):
            if core <= set(words(fact["subject"])):
                return rid
            if re.search(r"\d\D{0,12}\b(?:vs|versus)\b\.?\s*\d", str(fact.get("value") or "")) and any(
                    re.search(rf"\b{re.escape(w)}\s+(?:vs|versus)\b|\b(?:vs\.?|versus)\s+{re.escape(w)}\b", said, re.I) for w in core):
                return rid                               # "217 vs 162", "Co vs Fe": the line says which is whose
        if not here or name in here or any(self._same(name, x) for x in here):
            sure = set(name) - GENERIC
            return rid if not sure or sure & set(words(said)) or here else None
        same = [i for i in self.of[here[0]] if self.nodes[i]["label"] == self.nodes[rid]["label"]] or self.of[here[0]]
        self.moved += 1
        return same[0]

    def _other_condition(self, rid: str, fact: dict) -> tuple[str, str] | None:
        """(the condition in the record's name, the fact's) when both print one value of a unit, and not the same."""
        name = str(self.nodes[rid]["props"].get("name") or "")
        mine = AT.findall(name)
        if len(mine) != 1 or re.search(r"\d\s*(?:-|–|to|and|,)\s*[-−+]?\d", name.replace(mine[0][0], "", 1)) or re.search(r"\bto\b", name):
            return None
        v, unit = mine[0]
        theirs = {a.replace("−", "-") for a, u in AT.findall(f"{fact['context'] or ''}; {fact['subject']}") if u == unit}
        if len(theirs) != 1 or float(next(iter(theirs))) == float(v.replace("−", "-")):
            return None
        return v, next(iter(theirs))

    def _rest(self, name: str, own: set[tuple]) -> set[str]:
        """What a record's name says beside its samples."""
        gone = {w for o in own for w in o}
        return {w for w in words(name) if w not in gone and w not in GENERIC}

    def _sibling(self, rid: str, x: tuple | None, own: set[tuple], at: tuple[str, str] | None,
                 least: float = 0.34) -> str:
        """The record like ``rid`` of ``x`` or at ``at``: the one of the nearest name, ``least`` alike, else a new one."""
        n = self.nodes[rid]
        key = (rid, x, at)
        if key in self.made:
            return self.made[key]
        name = str(n["props"].get("name") or rid)
        want = self._rest(_at(name, at) if at else name, own)
        samples = {x} if x else own
        best, score = None, 0.0
        for i, m in self.nodes.items():
            if i == rid or m["label"] != n["label"] or m["props"].get("technique") != n["props"].get("technique"):
                continue
            theirs = self.own(i)
            if not samples & theirs or self._other_condition(i, {"context": f"{at[1]} {AT.search(name).group(2)}" if at else "", "subject": ""}):
                continue
            rest = self._rest(m["props"].get("name", ""), theirs)
            s = (len(want & rest) + 0.5) / (len(want | rest) + 0.5) - 0.1 * (len(theirs) - 1)
            if s > score:
                best, score = i, s
        if best and x in self.beside and techniques(name) == techniques(_name(self.nodes[best])):
            edges = [{e for e, _ in EDGE.findall(t)} for t in (name, _name(self.nodes[best]))]
            least = 0.34 if not all(edges) or edges[0] & edges[1] else least      # "XANES of Fe foil" is its Fe K-edge XANES
        if best is None or score < least:
            best = self._make(rid, x, own, at)
        self.moved += 1
        self.made[key] = best
        return best

    def _make(self, rid: str, x: tuple | None, own: set[tuple], at: tuple[str, str] | None) -> str:
        """A record like ``rid`` for the fact's sample or condition: its label, its own words, and its links except those
        to its samples; no value goes with it."""
        n = self.nodes[rid]
        name = str(n["props"].get("name") or "")
        if at:
            name = _at(name, at)
        if x:
            shown = next((str(self.nodes[i]["props"]["name"]) for i in self.of.get(x, [])), None) or self.spelled.get(x) or " ".join(x)
            if x in self.beside:                         # of the reference alone, whatever samples the name lists
                head, of_, tail = name.rpartition(" of ")
                cut = of_ and not EDGE.search(tail) and not techniques(tail) and any(set(o) & set(words(tail)) for o in own)
                name = f"{head} of {shown}" if cut else name
                edges = {a.capitalize() for a, _ in EDGE.findall(name)}
                if edges and not edges & set(re.findall(r"[A-Z][a-z]?", shown)):       # a foil has only its own edges
                    name = " ".join(EDGE.sub("", name).split())
            for o in [] if x in self.beside and cut else sorted(own, key=len, reverse=True):
                said = next((str(self.nodes[i]["props"].get("name") or "") for i in self.of.get(o, [])), "") or self.spelled.get(o, "")
                name = re.sub(r"(?<![\w/@.-])" + r"[\W_]*".join(map(re.escape, o)) + r"(?![\w/@-])[)\]]*(?!\s+(?:\d[spdf]\b|[KLM]\d?(?:,\d)?[- ]edge|LMM|foil))",
                              lambda m: m.group() if any(_clash(t, m.group()) for t in re.findall(r"[A-Za-z]+", said)) else "\0", name, flags=re.I)
            if x not in self.beside and not TREATED.search(shown):       # the sample as it was, beside the record of its treated form
                name = TREATED.sub("", name)
            name = re.sub("\0(?:(?:\\s*,|\\s+and|\\s+or|\\s+vs\\.?)+\\s+(?:and\\s+)?\0)+", "\0", name)      # "A, B and C" is one place
            if x in self.beside and cut:
                pass
            elif "\0" in name:                           # the new sample where the old one stood last
                head, _, tail = name.rpartition("\0")
                name = head.replace("\0", "") + shown + tail
            else:
                name = f"{name}, {shown}" if x not in self.beside else f"{name} of {shown}"
            name = re.sub(r"\s+([,)])", r"\1", " ".join(name.split())).strip(" ,-/") or n["label"]
            name += ")" * (name.count("(") - name.count(")"))
        if x in self.beside:                             # one record for one measurement of it, from whatever sample's it was made
            got = next((i for i, m in self.nodes.items() if m["label"] == n["label"] and m["props"].get("name") == name and self.own(i) == {x}), None)
            if got:
                return got
        kind = self.short(rid).split("/")[0]
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:70]
        new, k = f"{kind}/{slug}", 2
        while any(self.short(i) == new for i in self.nodes):
            new, k = f"{kind}/{slug}-{k}", k + 1
        nid = rid[:len(rid) - len(self.short(rid))] + new
        plain = {p: v for p, v in n["props"].items() if isinstance(v, str) and p in self.kept.get(n["label"], ()) or p == "technique"}
        self.nodes[nid] = {"label": n["label"], "props": {**plain, "name": name}}
        self.lines.append(f'{new} {n["label"]} @{{at}} | name="{name.replace(chr(34), chr(39))}"' + "".join(f"; {p}={v}" for p, v in plain.items()))
        for t, a, b in list(self.links):
            if a != rid or b not in self.nodes or t in ("SUPPORTS", "ABOUT", "REPORTED_IN", "PART_OF"):
                continue
            if x and b in self.things and self.nodes[b]["label"] in TESTED and self.things[b] in own:
                to = self.edges.get(t, {}).get("to") or [self.nodes[b]["label"]]
                same = [i for i in self.of.get(x, []) if self.nodes[i]["label"] in to]
                b = next((i for i in same if self.nodes[i]["label"] == self.nodes[b]["label"]), same[0] if same else None)
            if b and (t, nid, b) not in self.links:
                self.links.append((t, nid, b))
                self.lines.append(f"L {t} {new} {self.short(b)} @{{at}}")
        got = self.tie(nid, x) if x and not self.tied(nid) else None
        if got:
            self.links.append((got[0], nid, got[1]))
            self.lines.append(f"L {got[0]} {new} {self.short(got[1])} @{{at}}")
        return nid


# ------------------------------------------------------------------------------------------------ the quantity
SAME = (("co", "carbon monoxide"), ("co2", "carbon dioxide"), ("h2", "hydrogen", "her"), ("o2", "oxygen", "oer"), ("ch4", "methane", "methanation"),
        ("c2h4", "ethylene", "ethene"), ("c2h5oh", "ethanol", "etoh", "ch3ch2oh"), ("ch3oh", "methanol", "meoh"),
        ("hcooh", "hcoo", "hcoo-", "formate", "formic acid"), ("ch3cooh", "acetate", "acetic acid"), ("h2o", "water"), ("nh3", "ammonia"),
        ("n2", "nitrogen"), ("c3h7oh", "propanol", "n-propanol", "n-proh", "proh"), ("c2+", "c2+ products", "multicarbon", "multi-carbon"), ("c2h6", "ethane"))

FORMULAS = {g[0] for g in SAME} | {"hcoo", "hcoo-", "c2h5oh", "ch3ch2oh"}


def about_said(names: list[str], text: str, meaning: dict[str, str]) -> bool:
    """Whether a text names a species or material: by a name, its formula or an abbreviation; CO2 is not the ion CO2-, nor CO *CO."""
    all_ = {y.strip() for x in names for y in (x, *re.split(r"[()\[\]/,;]| or ", x)) if len(y.strip()) > 1}
    all_ |= {y for x in names for y in re.split(r"[\s()\[\],;]+", x) if len(y) > 1 and (re.search(r"[A-Z].*\d|\d.*[A-Z]", y) or sum(c.isupper() for c in y) > 1)}
    low = {x.lower() for x in all_}
    all_ |= {w for g in SAME if low & set(g) for w in g}
    all_ |= {k for k, v in meaning.items() if v and v.lower() in low} | {meaning[x] for x in low if len(x) > 2 and meaning.get(x)}
    all_ = {re.sub(r"[a-z]+", lambda m: m.group().upper(), x) if x.lower() in FORMULAS else x for x in all_}
    plain = str.maketrans("₀₁₂₃₄₅₆₇₈₉−⁻", "0123456789--")
    said = str(text or "").translate(plain)
    said += "".join(f" ; {v}" for k, v in meaning.items() if v and len(k) > 2 and k not in FORMULAS and re.search(rf"(?<![\w]){re.escape(k)}(?![\w])", said, re.I))
    bound = any(re.search(r"^[*•]|[*•]$|[-+]$", x.translate(plain)) for x in names)
    for x in all_:
        x = x.translate(plain).strip()
        exact = re.fullmatch(r"(?:[A-Z][a-z]?\d*)+", x)      # a formula: Co is not CO
        form = re.escape(x) if exact or not x[-1:].isalpha() else re.escape(x[:-1] if x[-1] in "sS" and len(x) > 4 else x) + "s?"
        for m in re.finditer(rf"(?<![A-Za-z0-9])(?:[jJiSYrF]|FE|TOF|TON|CE)?_?(?P<x>{form})(?![a-z0-9])" if exact else rf"(?<![A-Za-z0-9])(?P<x>{form})(?![a-z0-9])",
                             said, 0 if exact else re.I):
            if bound or not (said[:m.start("x")].endswith(("*", "•")) or re.match(r"[*•]|[-+](?![\w])", said[m.end():])):
                return True
        if exact and re.search(rf"(?<![A-Za-z0-9]){re.escape(x)}(?=R{{1,2}}\b|ER\b)", said):      # CO2RR, CO2ER
            return True
    return False


EARLIER = (("calcination", r"calcin(?:ed|ation|ing)"), ("activation", r"activat(?:ed|ion)(?! (?:carbon|energ\w+|barrier))"),
           ("pretreatment", r"pre-?\s?treat(?:ed|ment|ing)"), ("annealing", r"anneal(?:ed|ing)"))


def earlier_step(text: str, number: str, electric: bool = False) -> str | None:
    """The step before a measurement that a number was the setting of: "after calcination at 500 °C" -> calcination. The step
    has to say the number each time the text prints it; for an ``electric`` setting only a named pretreatment does."""
    number = number.lstrip("<>=~ ")
    n = rf"(?<![\w.]){re.escape(number)}(?![\d])(?!\.\d)"
    printed = len(re.findall(n, text)) if number else 0
    if not printed:
        return None
    if re.search(r"\bpre-?\s?treatment\b", " | ".join(text.split("|")[:2]), re.I) and "|" in text:
        return "pretreatment"
    if electric:
        return None
    for step, how in EARLIER:
        if len(re.findall(rf"\b(?:{how})\b[^;|]{{0,45}}?(?:\bat|\bto|\bfor|,|\()\s*(?:about |~|≈)?{n}", text, re.I)) == printed:
            return step
    if re.match(r"\s*(?:the )?spent\b", text, re.I) and len(re.findall(rf"\breach(?:ed|ing)\s*(?:about |~|≈)?{n}", text, re.I)) == printed:
        return "reaction"                                # how hot a spent sample had been
    return None


def printed_label(text: str, number: str) -> str:
    """The words a text prints right before a number: "COCE 81.5 %" -> COCE; none when they make it a condition."""
    m = re.search(rf"(?<![\w.]){re.escape(number)}(?!\d)", text)
    if not m:
        return ""
    before = re.split(r"[,;|(\[]|\d\s*(?:%|[A-Za-zµ°/²⁻¹-]+\d*)\s", text[:m.start()])[-1]
    got = re.search(r"([A-Za-zµΔηα-ω*][\w*{}./-]*(?:[ ][A-Za-z][\w/*-]*){0,3})\s*(?:=|:|is|was|of|about|~|≈|up to)?\s*$", before)
    said = got.group(1).strip() if got else ""
    while said and said.split()[0].lower() in ("at", "in", "with", "to", "from", "and", "for", "by", "under", "over", "after", "or", "the", "than", "of", "is", "was"):
        if said.split()[0].lower() in ("at", "in", "under", "with", "after", "for", "from", "to", "by", "over", "than"):
            return ""                            # a condition, not the name of the number
        said = said.partition(" ")[2]
    return said


def printed_beside(text: str, number: str, names: set[tuple]) -> tuple | None:
    """The sample a text gives a number for: "higher than Al2O3 (0.3056)"."""
    m = re.search(rf"\(\s*{re.escape(number)}(?!\d)", text)
    before = words(text[:m.start()]) if m else ()
    return max((n for n in names if before[-len(n):] == n), key=len, default=None)


def at_quantity(statement: str) -> str | None:
    """The quantity whose value a statement gives when it ends with it: "highest mineralization at RH" -> RH."""
    m = re.search(r"\b(?:at|at an?|near|around) ([A-Za-z][\w/ -]{0,30})$", statement.strip())
    return m.group(1).strip() if m and len(m.group(1).split()) <= 3 and not re.fullmatch(
        r"(?:the )?(?:very )?(?:end|start|beginning|onset|first|last|both|all|each|same|top|bottom|left|right|middle|cent(?:er|re))(?: \w+){0,2}", m.group(1).strip(), re.I) else None


def a_condition(text: str, number: str) -> bool:
    """Whether a text prints a number as a condition: after "at", "in", "under", "with", "after" or "for"."""
    m = re.search(rf"(?<![\w.]){re.escape(number)}(?!\d)", text)
    return bool(m and re.search(r"\b(?:at|in|under|with|after|for)\s+(?:~|≈|about |ca\.? )?$", text[:m.start()], re.I))


def beside_the_value(fact: dict, number: str, unit: str | None, key: str) -> str:
    """What to call a number a fact prints beside its own value, when a line files it under the value's quantity: "a peak at 241 cm-1, 150-350 cm-1
    region" gives a peak and a range looked at. ``""`` when the fact has no value of its own in that unit or the key is another quantity's."""
    value, text = str(fact.get("value") or ""), "; ".join(str(fact.get(k) or "") for k in ("context", "statement"))
    plain = lambda u: re.sub(r"\s*(?:vs\.?|versus)\s.*$", "", str(u or "").replace("−", "-")).strip()  # noqa: E731
    if not re.search(r"\d", value) or not unit or plain(unit) != plain(fact.get("unit")):
        return ""
    said = {w[:5] for w in words(fact["statement"])}
    sure = [w for w in key.lower().split("_") if len(w) > 2 and w not in UNLIKE] or [w for w in key.lower().split("_") if len(w) > 2]
    m = re.search(rf"(?<![\w.]){re.escape(number.lstrip('<>=~ '))}(?!\d)", text)
    if not m:
        return ""
    clause, after = re.split(r"[;,]", text[:m.start()])[-1], re.split(r"[;,]", text[m.end():])[0]
    here = {w[:5] for w in words(clause + " " + after)}
    if re.search(r"\b(?:region|window|range|scan(?:ned)?)\b", clause + after, re.I) and re.search(r"\d\s*(?:-|–|—|−|to|\.\.)\s*[-−]?\d", number) \
            and not re.search(r"window|range|region|interval", key) and not any(w[:5] in here for w in sure):
        return "range_examined"
    if "overpotential" in key and re.search(r"\bvs\.?\s|\bversus\s", str(unit)) and not re.search(r"\bvs\.?\s|\bversus\s", str(fact.get("unit") or "")):
        return "applied_potential"                       # an overpotential has no reference electrode
    if a_condition(text, number.lstrip("<>=~ ")) or not all(w[:5] in said for w in sure):
        return ""                                        # a setting, or a quantity the line names itself
    other = re.search(r"\b(?:than|vs\.?|versus|compared (?:to|with)|relative to)\s+(?:the |that of |for )*([A-Za-z][\w./-]*(?: [\w./-]+){0,3}?)\s*\(\s*(?:~|≈|about )?$", clause, re.I)
    return f"{key}_of_{'_'.join(words(other[1]))}" if other else ""      # "lower than the plain film (5.9)"


def said_kind(key: str, fact: dict, unit: str, record: str) -> str | None:
    """The quantity a key names, without what the fact does not say: a level is no activation energy, the energy of an absorption edge no binding
    energy, 9:1 no amount. None when the key stands."""
    text = " ; ".join(str(fact.get(k) or "") for k in ("subject", "statement", "context"))
    if re.match(r"activation_(?:free_)?energy$", key) and not re.search(r"activat|barrier|\bE[\s_]?[aₐ](?![a-z])|transition|\bTS|kinetic|Arrhenius|apparent", text, re.I) and re.search(r"\blevels?\b|diagram|energy change|ΔG", text, re.I):
        free = "free_" if re.search(r"free|\bG\b|ΔG", text, re.I) else ""
        return f"{free}energy_change" if re.search(r"change|difference|ΔG|ΔE", fact["statement"]) else f"{free}energy_level"
    if key == "electron_binding_energy" and (XAS_ONLY.search(f"{text} ; {record}") or EDGE.search(f"{text} ; {record}")) and not re.search(r"\bXPS\b|\bUPS\b|photoelectron|binding energ|valence band|Fermi", f"{text} ; {record}", re.I):
        return "photon_energy"
    if unit.strip().startswith(":") and re.search(r"(?:^|_)(?:amount|mass|volume|weight)$", key):
        return "molar_ratio" if re.search(r"\bmolar ratio", text, re.I) else "ratio"
    return None


def relative(key: str, fact: dict) -> str | None:
    """The name of a change in per cent filed under the quantity that changed ("CO2 conversion increase vs unfilled")."""
    if not key or CHANGE.search(key.replace("_", " ")) or str(fact.get("unit") or "").strip() != "%":
        return None
    text = re.sub(r"\s(?:as|when|while)\s[^,;()]*\b(?:(?:increas|decreas|chang|declin|improv|enhanc)(?:es|ed|ing)|drops|dropped|gains)\b[^,;()]*", "",
                  fact["statement"])                     # "stays above 90 % as the flow decreases"
    m = CHANGE.search(text)
    if m and len(re.findall(r"(?<![\d.])\d+(?:\.\d+)?", re.sub(r"±\s*[\d.]+", "", str(fact.get("value") or "")))) > 1 and not re.match(
            r"\s*(?:vs\b|versus|over|relative|compared|in\b|of\b)", text[m.end():]) and (
            re.search(r"(?:s|ed|ell|ose)$", m.group(0), re.I) or re.match(r"\s+(?:\w+ly|at|with|to|from|then|and)\b", text[m.end():])):
        return None                                      # "decreases with contact angle", 14.5 to 5.1 %: the levels, not the change
    m = m or re.search(CHANGE.pattern + r"(?=\s*(?:vs|versus|over|relative|compared))", fact["context"] or "", re.I)
    return f"{key}_{m.group(0).lower().rstrip('s')}" if m else None


def _short_for(letters: str, long: str) -> bool:
    """Whether an abbreviation can stand for the words: its letters in their order, from the first."""
    long, at = re.sub(r"[^a-z0-9]", "", long.lower()), 0
    if not long or letters[0] != long[0]:
        return False
    for c in letters:
        at = long.find(c, at) + 1
        if not at:
            return False
    return True


def other_quantity(key: str, said: str, meaning: str = "") -> str | None:
    """The quantity a printed label names when it is not ``key``; None when it agrees or says too little."""
    if " " in said and sum(c.isupper() for c in said.split()[0]) >= 2:   # "FE of ethylene", "COCE total"
        said = said.split()[0]
    tokens = [w for w in key.lower().split("_") if len(w) > 1]
    sure = [w for w in tokens if w not in UNLIKE] or tokens
    abbreviated = " " not in said and (sum(c.isupper() for c in said) >= 2 or len(said) <= 3)
    told = f"{said} {meaning}".lower()
    if not said or not re.search(r"[A-Za-z]{2}", said) or not tokens:
        return None
    if all(re.search(rf"\b{re.escape(w[:5])}", told) for w in sure):
        return None
    if abbreviated:
        letters = re.sub(r"[^a-z]", "", said.lower())
        species = re.match(r"(?:co2|co|hcooh|ch4|c2h4|c2\+?|h2|o2)(?=[a-z]{2})", said.lower())
        forms = [letters] + ([re.sub(r"[^a-z]", "", said[species.end():].lower())] if species else [])
        if any(f and _short_for(f, "".join(tokens)) for f in forms):
            return None
        if not meaning:
            return re.sub(r"[^a-z0-9]+", "_", said.lower()).strip("_") if sum(c.isupper() for c in said) >= 3 else None
        return re.sub(r"[^a-z0-9]+", "_", re.split(r"[,;(]", meaning)[0].lower()).strip("_")[:50] or None
    if any(re.search(rf"\b{re.escape(w[:5])}", told) for w in tokens) or len(said.split()) < 2:
        return None
    return re.sub(r"[^a-z0-9]+", "_", said.lower()).strip("_")[:50]
