"""The build API the model writes against (thin layer over split/cur.py's Doc).

Evidence is a sentence id ("7.3") wherever evidence is expected; code makes the verbatim quote. A value's quote is the
part of its first cited sentence around the printed number (the number must be printed there, or in a sentence next
to it; then that sentence is used and a note is kept).
"""
import copy
import functools
import inspect
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cur  # noqa: E402
from cur import Doc, Ev  # noqa: E402,F401
import textidx  # noqa: E402

SID = re.compile(r"^S?\d+\.\d+$")


def _where():
    fr = sys._getframe(2)                     # frame walk: inspect.stack() reads every source line and is slow
    while fr is not None:
        fn = fr.f_code.co_filename
        if not fn.endswith(("cur.py", "api.py")):
            return f"{os.path.basename(fn)}:{fr.f_lineno}"
        fr = fr.f_back
    return "?"


cur._where = _where      # problems point at the section file's line, not at this layer

# the per-record check normalizes the same page texts and quotes again and again (14 s of a 25 s build): memoize the
# normalizer in this process (same function, same results; scale's own code is not changed)
for _m in [m for k, m in list(sys.modules.items()) if k.endswith(("pgraph", "tools.util")) and m is not None]:
    if hasattr(_m, "match_text") and not hasattr(_m.match_text, "cache_info"):
        _m.match_text = functools.lru_cache(maxsize=8192)(_m.match_text)

KIND_LABEL = {"species": "ChemicalSpecies", "material": "Material", "catalyst": "Catalyst", "sample": "CatalystSample",
              "prep": "Preparation", "state": "CatalystState", "char": "Characterization", "electrolyte": "Electrolyte",
              "electrode": "Electrode", "cell": "ElectrochemicalCell", "test": "CatalyticTest", "ts": "TimeSeries",
              "reaction": "Reaction", "comp": "Computation", "model": "Model", "smodel": "StructureModel",
              "var": "Variable", "variable": "Variable", "claim": "Claim", "hyp": "Hypothesis",
              "hypothesis": "Hypothesis", "dataset": "Dataset", "analysis": "Analysis", "step": "ProcedureStep",
              "refel": "ReferenceElectrode", "method": "Method", "software": "Software", "instrument": "Instrument",
              "cat": "Catalyst", "elyte": "Electrolyte", "mat": "Material", "spec": "ChemicalSpecies",
              "calc": "Computation", "sim": "Computation", "inst": "Instrument", "proc": "Procedure"}
UNIT_SUFFIX = {"ev": "eV", "a": "Å", "ang": "Å", "nm": "nm", "um": "µm", "mm": "mm", "k": "K", "c": "°C", "h": "h",
               "min": "min", "s": "s", "mv": "mV", "v": "V", "ry": "Ry", "pct": "%", "percent": "%", "ml": "mL",
               "mg": "mg", "g": "g", "mm_s": "mm/s"}


DIMLESS = {"dimensionless", "unitless", "ratio", "fraction", "count", "counts", "number", "systems", "system",
           "layers", "layer", "atoms", "atom", "scans", "scan", "spectra", "cycles", "cycle", "points", "electrons",
           "replicates", "measurements", "samples", "ev/ev", "ev ev-1",
           "structures", "calculations", "candidates", "materials", "compounds", "surfaces", "sites", "atoms",
           "mole fraction", "molar ratio", "atomic ratio", "none", "-", "n/a", "a.u."}
DIMLESS_SILENT = {"dimensionless", "unitless", "ratio", "fraction", "none", "-", "n/a", "count", "counts", "number"}


UNIT_POW = re.compile(r"^\s*(?:[×x*]\s*10\s*\^?\s*([−\-–]?)\s*(\d{1,2})|10\s*(?:\^\s*([−\-–]?)|([−\-–]))\s*(\d{1,2}))\s+(\S.*)$")


def unit_power(u) -> tuple:
    """A unit that carries a power of ten ("10-5 mA/cm2", "×10^3 s-1", "10^-2 Ω"): (factor, the plain unit), so that
    the printed number times the factor is the quantity in the plain unit; else (1, u)."""
    m = UNIT_POW.match(str(u or ""))
    if not m:
        return 1, u
    if m.group(2):
        sign, k = m.group(1), m.group(2)
    else:
        sign, k = (m.group(3) or m.group(4) or ""), m.group(5)
    return 10.0 ** (-int(k) if sign else int(k)), m.group(6).strip()


def norm_unit(u: str) -> str:
    """Spelling only, never a conversion: dimensionless words -> "1"; "mol/gcat*h" -> "mol gcat-1 h-1"."""
    t = str(u).strip()
    if t.lower() in DIMLESS:
        return "1"
    if re.fullmatch(r"[A-Za-zµμ]+(?:\s*/\s*[A-Za-zµμ_]+){2,}", t):      # mol/gcat/h
        a, *den = [x.strip() for x in t.split("/")]
        return _order(" ".join([a] + [f"{d}-1" for d in den]))
    m = re.fullmatch(r"([A-Za-zµμ]+)\s*/\s*\(?([A-Za-zµμ_]+(?:\s*[*·.]\s*[A-Za-zµμ_]+)*)\)?", t)
    if m and not re.search(r"vs|RHE|SHE", t):
        den = re.split(r"\s*[*·.]\s*", m.group(2))
        return _order(" ".join([m.group(1)] + [f"{d}-1" for d in den]))
    return _order(t)


def _order(t: str) -> str:
    """One spelling for a product of unit factors: "mol h^-1 g_cat^-1" -> "mol gcat-1 h-1" (carets and subscript
    underscores dropped; numerator factors first, then the inverse factors alphabetically). Anything that is not a
    plain product of factors is returned unchanged."""
    toks = t.replace("^", "").split()
    if len(toks) < 2 or not all(re.fullmatch(r"[A-Za-zµμ_]+(-?\d+)?", x) for x in toks):
        return t
    toks = [x.replace("_", "") for x in toks]
    pos = [x for x in toks if not re.search(r"-\d+$", x)]
    neg = sorted(x for x in toks if re.search(r"-\d+$", x))
    return " ".join(pos + neg)


STRICT = os.environ.get("ENGINE_STRICT_VALUES", "1") != "0"
# refusing a number printed in no cited sentence (or neighbour) also refuses correct ones (run setpoints stepped
# through a stated range that the figures plot) far more often than wrong ones: off unless ENGINE_REFUSE_UNPRINTED=1
REFUSE_UNPRINTED = os.environ.get("ENGINE_REFUSE_UNPRINTED", "0") == "1"
# words that stand in for a number without printing one (checked in the qualifier as well as as_reported)
VAGUE = re.compile(r"\b(?:overnight|room temperature|ambient|a trace|several|a few)\b", re.I)
NUMWORD = re.compile(r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|"
                     r"fifty|hundred|thousand|half|twice|double|triple|threefold|twofold|tenfold|dozen|once)\b", re.I)
CONSTANTS = (8.314, 96485.0, 96485.3, 96500.0, 6.022e23, 1.602e-19, 1.381e-23, 6.626e-34, 0.0591, 0.05916)
INEQ = re.compile(r"(>|<|≥|≤|⩾|⩽|\babove|\bbelow|\bover|\bexceed\w*|\bmore than|\bless than|\bgreater than|"
                  r"\bhigher than|\blower than|\bunder|\bup to|\bat least|\bat most|\bin excess of|\bmaximum of)"
                  r"\s*[~≈]?\s*$", re.I)


class Api:
    def __init__(self, d: Doc, ix: textidx.Index):
        self.d, self.ix = d, ix
        spec = d.spec
        self.labels = set(spec["nodes"])
        self.vfields = set((spec.get("value") or {}).get("properties") or {}) or {
            "as_reported", "basis", "boolean_value", "bound", "definition", "evidence_ids", "id", "lower",
            "missing_reason", "note", "qualifier", "status", "target", "text_value", "uncertainty", "uncertainty_kind",
            "unit", "unresolved_target", "upper", "value", "variable", "replicates", "relative_to", "phase"}
        allp = [(k, v) for n in list(spec["nodes"].values()) + [spec["common"]["node"]]
                for k, v in (n.get("properties") or {}).items() if isinstance(v, dict)]
        self.maps = {k for k, v in allp if v.get("type") == "map" and (v.get("items") or {}).get("type") == "value"}
        self.lists = {k for k, v in allp if v.get("type") == "list"}
        self.fixes: list[str] = []      # mechanical repairs code made (reported, not hidden)
        self.moved: list[str] = []      # values whose number was found in a neighbouring sentence
        self.refused: list[str] = []    # values whose number is printed in none of their cited sentences
        self.values: list[dict] = []    # every V() made: for the checks
        self.made: list[str] = []       # the section file each value was made in
        self.used: set = set()          # (sentence id, number) pairs some value quotes: for the completeness pass

    # ---------------------------------------------------------------- evidence
    def E(self, sid, where=None, quote=None, **extra) -> Ev:
        if isinstance(sid, Ev):
            return sid
        sid = str(sid).strip()
        if not SID.match(sid):
            return self.d.ev(sid, where=where, **extra)          # tolerated: a verbatim quote instead of an id
        s = self.ix.sent.get(sid)
        if s is None:
            self.d._problem(f"no sentence {sid!r} (ids are <page>.<n> as in the page texts)")
            return Ev(source=self.d.source, locator="p. ?", kind="text", quote="")
        q = quote or (s if len(s) <= 160 else textidx.window(s, 0, 0, 150))
        return self.d.ev(q, where=where, page=self.ix.page_of(sid), **extra)

    def _verbatim(self, q: str) -> bool:
        if not hasattr(self, "_alltext"):
            self._alltext = re.sub(r"\s+", " ", " ".join(self.ix.sent.values()))
        return re.sub(r"\s+", " ", q.strip()) in self._alltext

    def _evs(self, evs):
        return [self.E(e) for e in evs]

    # ---------------------------------------------------------------- values
    def V(self, value, unit, *evs, **fields) -> dict:
        fields = {k: x for k, x in fields.items() if x is not None}     # variable=None, target=None: not given
        for k in ("lower", "upper", "uncertainty"):      # a bound given as a value object (lower=V(50, ...)): its number
            x = fields.get(k)
            if isinstance(x, dict) and isinstance(x.get("value"), (int, float)):
                fields[k] = x["value"]
                self.fixes.append(f"{k}=V(...) -> its number")
        if isinstance(value, dict) and isinstance(value.get("value"), (int, float)):
            # V(C(...), ...) / V(V(...), ...): a value given as the number: its number (and its uncertainty)
            self.fixes.append(f"V(<value {value['value']}>, ...) -> its number")
            if "uncertainty" in value and "uncertainty" not in fields:
                fields["uncertainty"] = value["uncertainty"]
            unit = unit or value.get("unit")
            value = value["value"]
        if value is None:                             # no number: the printed word as a text value, else not reported
            ar = fields.pop("as_reported", None)
            self.fixes.append(f"V(None, {unit!r}) -> {'text value' if ar else 'not reported'}")
            if isinstance(ar, str) and ar.strip():
                return self.T(ar, *evs, **{k: v for k, v in fields.items() if k in ("id", "variable", "target", "note")})
            return self.NR("not_stated_in_source", **{k: v for k, v in fields.items() if k in ("id", "variable", "target")})
        if isinstance(value, str):                    # words, not a number: a text value
            try:
                value = float(value.replace("−", "-")) if re.fullmatch(r"\s*[−-]?\d+(\.\d+)?\s*", value) else value
            except ValueError:
                pass
        ar = fields.get("as_reported")
        if (unit in ("", None) and isinstance(ar, str) and re.search(r"[A-Za-z]{2}", ar)
                and not re.search(r"\d", ar.replace(str(value), "", 1))):
            self.fixes.append(f"V({value!r}, '', as_reported={ar[:30]!r}) -> text value")
            fields.pop("as_reported")
            value = ar
        if isinstance(value, str):
            fields.pop("text_value", None)
            self.fixes.append(f"V({value[:30]!r}) -> text value")
            return self.T(value, *evs, **fields)
        q = fields.get("qualifier")
        if STRICT and isinstance(value, (int, float)) and not (isinstance(ar, str) and re.search(r"\d", ar)) \
                and isinstance(q, str) and VAGUE.search(q):
            ar = q      # vague words put in the qualifier ("overnight") instead of as_reported: same refusal below
        if STRICT and isinstance(value, (int, float)) and isinstance(ar, str) and re.search(r"[A-Za-z]{3}", ar) \
                and not re.search(r"\d", ar) and not NUMWORD.search(ar):
            # the printed words carry no number ("overnight", "room temperature", "a trace", "ambient"): a number made
            # from them is an interpretation, not a value: the words as a text value
            self.fixes.append(f"V({value!r}, as_reported={ar[:30]!r}): no number printed -> text value")
            self.refused.append(f"{value} {unit} as {ar[:30]!r}")
            return self.T(ar, *evs, **{k: x for k, x in fields.items() if k in ("id", "variable", "target", "note")})
        if False and STRICT and isinstance(value, (int, float)) and any(abs(value - c) <= 1e-3 * abs(c) for c in CONSTANTS) \
                and not fields.get("variable"):     # off: a constant the paper's equation prints is a value it reports
            # a physical constant of an equation (R = 8.314, F = 96485) is not a measured or set value
            self.fixes.append(f"V({value!r}): physical constant -> dropped")
            self.refused.append(f"{value} {unit} constant")
            return self.T(f"physical constant {value} {unit}", *evs, **{k: x for k, x in fields.items() if k in ("id",)})
        if value == 0 and isinstance(unit, str) and re.search(r"[A-Z]{2,}|[A-Za-z]{3,}\s+[A-Za-z]{3,}", unit) \
                and not re.search(r"\bvs\b|RHE|SHE|Ag", unit):
            self.fixes.append(f"V(0, {unit[:30]!r}) -> text value")
            return self.T(fields.pop("as_reported", None) or unit, *evs, **fields)
        if unit in ("", None):
            unit = "1"
        upow, plain_unit = unit_power(unit)
        if upow != 1:
            self.fixes.append(f"unit {unit!r} -> {plain_unit!r}, number x {upow:g}")
            unit = plain_unit
        u2 = norm_unit(unit)
        if u2 != unit:
            self.fixes.append(f"unit {unit!r} -> {u2!r}")
            if u2 == "1" and unit.strip().lower() not in DIMLESS_SILENT:
                fields["note"] = "; ".join(([fields["note"]] if fields.get("note") else []) + [f"printed unit: {unit}"])
            unit = u2
        if not evs:
            self.d._problem(f"V({value!r}, {unit!r}): no evidence")
        items, placed = [], False
        num = value if isinstance(value, (int, float)) and not isinstance(value, bool) else None
        sids = [str(e).strip() for e in evs if not isinstance(e, Ev) and SID.match(str(e))]
        if num is not None and sids and not any(isinstance(e, Ev) for e in evs) and STRICT:
            # the number must be printed in a cited sentence (or a neighbour), or be a bound of the range given:
            # a value from vague words ("overnight", "room temperature", "a trace"), a sum or step the text does not
            # print, or a formula digit (O2, CO2) is refused: its printed words as a text value, else not reported
            pool = [c for sid in sids for c in [sid] + (self.ix.neighbours(sid, 3) if sid in self.ix.sent else [])]
            bnds = [fields.get(k) for k in ("lower", "upper") if isinstance(fields.get(k), (int, float))]
            if REFUSE_UNPRINTED and not any(textidx.printed(self.ix.sent.get(c, "")
                                                            , x) for c in pool for x in [num] + bnds):
                ar = fields.get("as_reported")
                self.fixes.append(f"V({value!r}, {unit!r}): not printed in {', '.join(sids)} -> refused")
                self.refused.append(f"{value} {unit} @ {','.join(sids)}")
                keep = {k: x for k, x in fields.items() if k in ("id", "variable", "target", "note")}
                if isinstance(ar, str) and re.search(r"[A-Za-z]{3}", ar):
                    return self.T(ar, *evs, **keep)
                return self.NR("not_stated_in_source", **{k: x for k, x in keep.items() if k != "note"})
            if sids[0] not in pool[:1] or textidx.find_number(self.ix.sent.get(sids[0], ""), num) < 0:
                # cite the sentence that prints the number first, so its quote is taken around it
                for c in pool:
                    if textidx.find_number(self.ix.sent.get(c, ""), num) >= 0:
                        evs = (c,) + tuple(e for e in evs if str(e).strip() != c)
                        break
        for e in evs:
            if isinstance(e, Ev) or num is None or not SID.match(str(e)) or placed:
                items.append(self.E(e))
                continue
            sid = str(e).strip()
            cands = [sid] + (self.ix.neighbours(sid) if sid in self.ix.sent else [])
            hit = None
            for c in cands:
                s = self.ix.sent.get(c, "")
                pos = textidx.find_number(s, num)
                if pos >= 0:
                    hit = (c, s, pos)
                    break
            if hit is None:
                # also accept the bounds of a range value
                for k in ("lower", "upper"):
                    b = fields.get(k)
                    if isinstance(b, (int, float)) and textidx.find_number(self.ix.sent.get(sid, ""), b) >= 0:
                        hit = (sid, self.ix.sent[sid], textidx.find_number(self.ix.sent[sid], b))
                        break
            if hit is None:
                self.d._problem(f"V({value!r}, {unit!r}): the number is not printed in sentence {sid} "
                                f"({self.ix.sent.get(sid, '?')[:90]!r})")
                items.append(self.E(sid))
            else:
                c, s, pos = hit
                fac, hdr = self.ix.col_multiplier(s, pos) if hasattr(self.ix, "col_multiplier") else (1, "")
                if fac != 1 and isinstance(value, (int, float)):
                    # a table column whose header carries a power of ten ("σ2×103 (Å2)"): the printed cell is not
                    # the quantity; the quantity is the cell times the factor (the printed number stays as reported)
                    fields.setdefault("as_reported", s[pos:pos + 12].split("|")[0].split(" ")[0])
                    value = round(value * fac, 12)
                    if isinstance(fields.get("uncertainty"), (int, float)):
                        fields["uncertainty"] = round(fields["uncertainty"] * fac, 12)
                    fields["note"] = "; ".join(([fields["note"]] if fields.get("note") else []) +
                                               [f"column header {hdr!r}: printed cell x {fac:g}"])
                    self.fixes.append(f"V({num!r}): column header {hdr!r} -> x {fac:g}")
                rat = textidx.ratio_at(s, pos)
                if rat and not fields.get("variable", "").startswith("var/ratio") and ":" in rat:
                    # one part of a printed ratio ("1:4") is not a value: the ratio as printed
                    self.fixes.append(f"V({num!r}): part of the ratio {rat!r} -> text value")
                    return self.T(rat, c, **{k: x for k, x in fields.items() if k in ("id", "variable", "target", "note")})
                if not any(k in fields for k in ("bound", "lower", "upper")) and not str(unit).strip().startswith("V") \
                        and fac == 1:
                    rg = textidx.range_at(s, pos)
                    if rg and rg[0] != rg[1]:
                        # one end of a printed range ("25–28 wt%") is not the value: the range
                        fields["lower"], fields["upper"] = rg
                        fields.setdefault("as_reported", f"{rg[0]:g}–{rg[1]:g}")
                        self.fixes.append(f"V({num!r}): end of the printed range {rg} -> range")
                ineq = INEQ.search(s[max(0, pos - 22):pos])
                if ineq and not any(k in fields for k in ("bound", "lower", "upper")):
                    # "> 12", "above 150", "up to 30": a bound, not the value itself
                    w = ineq.group(1).lower()
                    fields["bound"] = "upper" if re.match(r"<|≤|below|less|lower|under|up to|at most|max", w) else "lower"
                    fields.setdefault("as_reported", (ineq.group(0) + s[pos:pos + 12].split(" ")[0]).strip())
                    self.fixes.append(f"V({value!r}): printed after {w!r} -> bound {fields['bound']}")
                self.used.add((c, round(float(num), 6)))
                for k in ("lower", "upper"):
                    if isinstance(fields.get(k), (int, float)):
                        self.used.add((c, round(float(fields[k]), 6)))
                if c != sid:
                    self.moved.append(f"{value} {unit}: {sid} -> {c}")
                items.append(self.E(c, quote=textidx.window(s, pos)))
            placed = True
        if upow != 1 and isinstance(value, (int, float)) and "column header" not in str(fields.get("note", "")):
            # the power of ten was in the unit ("4.95, 10-5 mA/cm2"): the quantity is the printed number times it
            fields.setdefault("as_reported", f"{value:g}")
            value = round(value * upow, 15)
            for k in ("lower", "upper", "uncertainty"):
                if isinstance(fields.get(k), (int, float)):
                    fields[k] = round(fields[k] * upow, 15)
            fields["note"] = "; ".join(([fields["note"]] if fields.get("note") else []) + [f"printed in units of {upow:g} {unit}"])
        v = self.d.val(value, unit, *items, **self._clean(fields))
        if isinstance(v.get("lower"), (int, float)) and isinstance(v.get("upper"), (int, float)):
            v.pop("value", None)                      # a range: lower-upper, not also a value
            v.pop("bound", None)
        elif ("lower" in v) != ("upper" in v):         # one bound alone: keep the number, the bound text in the note
            b = "lower" if "lower" in v else "upper"
            v["note"] = "; ".join(([v["note"]] if v.get("note") else []) + [f"{b}: {v.pop(b)}"])
        self.values.append(v)
        self.made.append(_where().split(":")[0])
        return v

    def _clean(self, fields: dict) -> dict:
        """Value fields the schema has no slot for go into the note; a free-text qualifier too."""
        out, notes = {}, []
        for k, x in fields.items():
            if k == "qualifier" and x not in ("exact", "approximate"):
                if re.match(r"^\s*(~|≈|about|approx|ca)", str(x), re.I):
                    out["qualifier"] = "approximate"
                else:
                    notes.append(str(x))
                continue
            if self.vfields and k not in self.vfields:
                notes.append(f"{k}: {x}")
                continue
            out[k] = x
        if notes:
            out["note"] = "; ".join(([out["note"]] if out.get("note") else []) + notes)
            self.fixes.append(f"value fields to note: {notes}")
        return out

    def _mapval(self, key, x):
        if isinstance(x, dict) and ("status" in x or "_ev" in x):
            return x
        if isinstance(x, bool):
            return {"status": "present", "boolean_value": x}
        if isinstance(x, (int, float)):
            suf = key.rsplit("_", 1)[-1].lower() if "_" in key else ""
            return {"status": "present", "value": x, "unit": UNIT_SUFFIX.get(suf, "not stated"), "as_reported": str(x)}
        if isinstance(x, (list, tuple)):
            return {"status": "present", "text_value": ", ".join(map(str, x))}
        if isinstance(x, dict):
            return {"status": "present", "text_value": "; ".join(f"{k}: {v}" for k, v in x.items())}
        return {"status": "present", "text_value": str(x)}

    def _props(self, props: dict) -> dict:
        for k in [k for k, v in props.items() if v is None or v == ""]:   # None / "": leave the property out
            del props[k]
        if "unmodeled" in props:                     # a list of texts
            um = props["unmodeled"]
            um = um if isinstance(um, list) else [um]
            props["unmodeled"] = [x if isinstance(x, str) else
                                  ("; ".join(f"{k}: {v}" for k, v in x.items()) if isinstance(x, dict) else str(x))
                                  for x in um]
        def raw(x):
            """A value dict written by hand instead of with V() (no status, sentence ids as evidence) -> V()."""
            if (isinstance(x, dict) and isinstance(x.get("value"), (int, float))
                    and not isinstance(x.get("value"), bool)):
                ev = x.get("evidence_ids") or x.get("evidence") or []
                ev = [ev] if isinstance(ev, str) else ev
                if ev and all(isinstance(e, str) for e in ev) and ("status" not in x or all(SID.match(e) for e in ev)):
                    rest = {kk: vv for kk, vv in x.items()
                            if kk not in ("value", "unit", "evidence_ids", "evidence", "status")}
                    self.fixes.append(f"hand-written value {x.get('id', '')} -> V()")
                    return self.V(x["value"], x.get("unit"), *ev, **rest)
            if isinstance(x, dict) and isinstance(x.get("text_value"), str):
                ev = x.get("evidence_ids") or x.get("evidence") or []
                ev = [ev] if isinstance(ev, str) else ev
                if ev and all(isinstance(e, str) and SID.match(e) for e in ev):
                    rest = {kk: vv for kk, vv in x.items()
                            if kk not in ("text_value", "evidence_ids", "evidence", "status")}
                    self.fixes.append(f"hand-written text value {x.get('id', '')} -> T()")
                    return self.T(x["text_value"], *ev, **rest)
            return x
        for k in list(props):
            if isinstance(props[k], list):
                props[k] = [raw(x) for x in props[k]]
            elif isinstance(props[k], dict) and "value" in props[k]:
                props[k] = raw(props[k])
            if isinstance(props[k], list):          # value ids: snake_case, unique within the list
                seen = set()
                for x in props[k]:
                    if isinstance(x, dict) and isinstance(x.get("id"), str):
                        i = re.sub(r"[^a-z0-9_]+", "_", x["id"].lower()).strip("_") or "v"
                        i = i if i[0].isalpha() else "v_" + i
                        base, n = i, 2
                        while i in seen:
                            i, n = f"{base}_{n}", n + 1
                        seen.add(i)
                        x["id"] = i
            if isinstance(props[k], dict) and "status" not in props[k] and k not in ("unmodeled",):
                bad = [kk for kk in props[k] if not re.fullmatch(r"[a-z][a-z0-9_]*|pH", str(kk))]
                for kk in bad:                         # map keys: snake_case (validation_mae_eV -> validation_mae_ev)
                    key = re.sub(r"[^a-z0-9_]+", "_", str(kk).lower()).strip("_") or "item"
                    props[k][key if key[0].isalpha() else "k_" + key] = props[k].pop(kk)
            if k in self.maps and isinstance(props[k], dict) and "status" in props[k]:
                # one value given where a map of values is expected: it is one entry of the map, not the map
                self.fixes.append(f"{k}: a single value -> map entry")
                props[k] = {str(props[k].get("id") or "note"): props[k]}
            if k in self.maps and isinstance(props[k], dict):
                m = {}
                for kk, x in props[k].items():
                    key = re.sub(r"[^a-z0-9_]+", "_", str(kk).lower()).strip("_") or "item"
                    if not key[0].isalpha():
                        key = "k_" + key
                    m[key] = self._mapval(key, x)
                props[k] = m
        return props

    def T(self, text, *evs, **fields) -> dict:
        if fields.get("unit") in ("", None):
            fields.pop("unit", None)
        return self.d.text(text, *self._evs(evs), **self._clean(fields))

    def NR(self, reason="not_stated_in_source", **fields) -> dict:
        return self.d.nr(reason, **fields)

    def C(self, tid, row, col, unit, *evs, **fields) -> dict:
        if evs:                      # a cell's evidence is its table row: extra evidence (R(...), sentence ids) is dropped
            self.fixes.append(f"C({tid!r}, {row}, {col}, ...): {len(evs)} extra evidence argument(s) dropped (a cell's "
                              "evidence is its table row)")
        fields = self._clean(fields)
        rows = self.d.table(tid)
        txt, head = "", ""
        if rows and 0 <= row < len(rows):
            hdr = rows[0]
            j = col if isinstance(col, int) else next((k for k, h in enumerate(hdr) if str(col).lower() in h.lower()), None)
            if j is not None and j < len(rows[row]):
                txt = rows[row][j].strip()
                head = hdr[j] if j < len(hdr) else ""
        if unit in ("", None, "1") and textidx.header_unit(head):
            # no unit given: the one the column header prints ("i0 (*10-5 mA/cm2)" -> mA/cm2)
            try:
                unit = norm_unit(textidx.header_unit(head))
                self.fixes.append(f"C({tid!r}, {row}, {col!r}): unit from the column header {head!r} -> {unit}")
            except Exception:  # noqa: BLE001 - a header that is not a unit: leave it to the caller's unit
                pass
        unit = norm_unit(unit) if unit not in ("", None) else "1"
        m = re.fullmatch(r"([−\-–+]?)\s*(\d*\.\d+|\d+)", txt)
        if m and (txt.startswith((".", "-.", "−.", "–.", "+")) or "−" in txt or "–" in txt):
            num = float(("-" if m.group(1) in ("−", "-", "–") else "") + ("0" + m.group(2) if m.group(2).startswith(".") else m.group(2)))
            v = self.d.val(num, unit, self.d.row_ev(tid, row), **{"as_reported": txt, **fields})
        else:
            v = self.d.cell(tid, row, col, unit, **fields)
        fac = textidx._power(head) if head else 1
        if fac != 1 and isinstance(v.get("value"), (int, float)) and not isinstance(v.get("value"), bool):
            # a column header with a power of ten ("i0 (*10-5 mA/cm2)", "σ2×103 (Å2)"): the cell is not the quantity;
            # the quantity is the cell times the factor, and the printed cell stays as reported
            v.setdefault("as_reported", txt)
            v["value"] = round(v["value"] * fac, 15)
            if isinstance(v.get("uncertainty"), (int, float)):
                v["uncertainty"] = round(v["uncertainty"] * fac, 15)
            v["note"] = "; ".join(([v["note"]] if v.get("note") else []) + [f"column header {head!r}: printed cell x {fac:g}"])
            self.fixes.append(f"C({tid!r}, {row}, {col!r}): column header {head!r} -> x {fac:g}")
        self.values.append(v)
        self.made.append(_where().split(":")[0])
        return v

    def R(self, tid, row=0) -> Ev:
        return self.d.row_ev(tid, row)

    # ---------------------------------------------------------------- records
    def _kind_label(self, kind):
        """The label an id prefix names: the table above, else a label of that name (feed -> Feed, reactor -> Reactor)."""
        return KIND_LABEL.get(kind) or next((l for l in self.labels if l.lower() == str(kind).lower().replace("-", "")), None)

    def N(self, id, *evs, **props) -> str:
        # N(id, "CatalyticTest", ..., label="CO2RR at 200 mA") gave the record type twice and raised for every record a
        # helper made: the positional one is the type, a keyword label beside it is the record's name
        if evs:
            label, evs = evs[0], evs[1:]
            if "label" in props:
                kw = props.pop("label")
                if kw != label and "name" not in props:
                    props["name"] = str(kw)
                self.fixes.append(f"{id}: label given twice -> keyword label as name")
        else:
            label = props.pop("label", None)
        kind = str(id).split("/")[0]
        # words given where evidence goes: a long text, or a short label that is not verbatim in the paper
        # (N("elyte/x", "Electrolyte", "1 M KOH + 1 M K15NO3", "8.4") would become a quote no check can find)
        words = [e for e in evs if isinstance(e, str) and not SID.match(e.strip())
                 and (len(e) > 25 or not self._verbatim(e))]
        if words:                                     # N(id, "Claim", "<statement>", ...): words are not evidence
            evs = tuple(e for e in evs if e not in words)
            lab = label if label in self.labels else self._kind_label(kind)
            key = "statement" if lab in ("Claim", "Hypothesis") else "description"
            if key not in props:
                props[key] = words.pop(0)
            if words:
                props["note"] = "; ".join(([props["note"]] if props.get("note") else []) + words)
            self.fixes.append(f"{id}: positional text -> {key}")
        if label not in self.labels:
            real = self._kind_label(kind)
            if real is None:
                self.d._problem(f"N({id!r}): unknown label {label!r}")
            else:
                if real in ("Claim", "Hypothesis") and "statement" not in props and len(str(label)) > 20:
                    props["statement"] = label
                elif len(str(label)) > 20 and "name" not in props:
                    props["name"] = label
                self.fixes.append(f"{id}: label {str(label)[:30]!r} -> {real}")
                label = real
        # one record's own copy of every value: a conditions dict built once and given to several records
        # (`conditions=dict(cond)` is a shallow copy) would otherwise carry the first record's evidence ids
        props = copy.deepcopy(props)
        if "name" not in props:
            props["name"] = (props.get("statement") or str(id).split("/")[-1].replace("-", " "))[:120]
        props = self._props(props)
        self._fit(str(id), label, props, self.allowed(label), self.d.spec["nodes"].get(label, {}).get("properties") or {})
        nid = self.d.rid(id)
        if nid in self.d.nodes:                       # the same record written twice: merge what is new
            n = self.d.nodes[nid]
            for k, v in props.items():
                if k not in n["props"]:
                    self.d.set(id, k, v)
                elif isinstance(v, list) and isinstance(n["props"][k], list):
                    new = [x for x in v if x not in n["props"][k]]
                    if new and k != "unmodeled":
                        self.d.add(id, k, *new)
            self.fixes.append(f"{id}: written twice -> merged")
            return nid
        return self.d.node(id, label, *self._evs(evs), **props)

    def _enum_props(self, label=None, edge=None) -> dict:
        spec = self.d.spec
        out = {}
        if edge:
            out.update(spec["common"].get("link", {}).get("properties") or {})
            out.update((spec["edges"].get(edge) or {}).get("properties") or {})
            return out
        out.update(spec["common"]["node"].get("properties") or {})
        for lab in [label] + list((spec["nodes"].get(label) or {}).get("ancestors") or []):
            out.update((spec["nodes"].get(lab) or {}).get("properties") or {})
        return out

    def _fit(self, rid, label, props, ok, _own=None, edge=None) -> None:
        """Fit props to the schema before cur checks them: undeclared -> unmodeled (nodes) or note (links); an enum
        value off the list -> 'other' when allowed (the printed word kept in unmodeled/note), else moved likewise;
        a scalar where a list is declared -> [scalar]; an empty `unit` -> "1"."""
        specp = self._enum_props(label, edge)
        extra = []
        for k in list(props):
            if k in ("evidence", "unmodeled", "note"):
                continue
            v = props[k]
            sp = specp.get(k)
            if sp is None or (ok is not None and k not in ok):
                props.pop(k)
                txt = v.get("text_value") if isinstance(v, dict) and "text_value" in v else (
                    f"{v.get('value')} {v.get('unit', '')}".strip() if isinstance(v, dict) and "value" in v else
                    json.dumps(v, ensure_ascii=False, default=str)[:300] if not isinstance(v, str) else v)
                extra.append(f"{k}: {txt}")
                self.fixes.append(f"{rid}: undeclared {k} -> {'note' if edge else 'unmodeled'}")
                continue
            if not isinstance(sp, dict):
                continue
            t = sp.get("type")
            if t == "enum" and isinstance(v, str) and v not in sp.get("values", []):
                if "other" in sp.get("values", []):
                    props[k] = "other"
                else:
                    props.pop(k)
                extra.append(f"{k}: {v}")
                self.fixes.append(f"{rid}: {k} {v!r} not in enum -> {'other' if k in props else 'moved'}")
            elif t == "list" and not isinstance(v, (list, tuple)):
                props[k] = [v]
                self.fixes.append(f"{rid}: {k} scalar -> list")
            elif t == "list" and (sp.get("items") or {}).get("type") == "enum":
                vals = sp["items"].get("values", [])
                bad = [x for x in v if isinstance(x, str) and x not in vals]
                if bad:
                    props[k] = [x for x in v if x not in bad] + (["other"] if "other" in vals and "other" not in v else [])
                    extra.append(f"{k}: {', '.join(bad)}")
                    self.fixes.append(f"{rid}: {k} {bad} not in enum")
        if props.get("unit") == "":
            props["unit"] = "1"
        if extra:
            if edge:
                props["note"] = "; ".join(([props["note"]] if props.get("note") else []) + extra)
            else:
                um = props.get("unmodeled") or []
                props["unmodeled"] = (um if isinstance(um, list) else [um]) + extra

    def L(self, type, source, target, *evs, **props) -> str:
        edges = self.d.spec["edges"]
        if type not in edges and source in edges:      # L(source, TYPE, target): the order a sentence reads in
            self.fixes.append(f"L({type}, {source}, ...) -> L({source}, {type}, ...)")
            type, source = source, type
        if type not in edges and isinstance(type, str) and "_" in type:   # USES_INPUT -> HAS_INPUT: the one edge
            same = [e for e in edges if e.split("_", 1)[-1] == type.split("_", 1)[-1]]   # with that object word
            if len(same) == 1:
                self.fixes.append(f"edge {type} -> {same[0]}")
                type = same[0]
        props = self._props(copy.deepcopy(props))
        if type in self.d.spec["edges"]:
            self._fit(f"{type} {source}", None, props, None, edge=type)
        return self.d.link(type, source, target, *self._evs(evs), **props)

    def ADD(self, id, prop, *values) -> None:
        values = copy.deepcopy(values)                       # a value dict shared by several records (see N)
        if prop != "unmodeled":                              # hand-written value dicts -> V() (see _props)
            values = tuple(self._props({"_": list(values)})["_"])
        n = self.d.nodes.get(self.d.rid(id))
        if prop == "unmodeled":                              # a list of plain texts
            if n is not None:
                txt = [v.get("text_value") if isinstance(v, dict) else str(v) for v in values]
                n["props"].setdefault("unmodeled", []).extend(t for t in txt if t)
                self.d._check_one(n)
            return
        if prop in self.maps:                                 # ADD to a map of values: each value is one entry
            cur = n["props"].get(prop) if n is not None else None
            cur = dict(cur) if isinstance(cur, dict) and "status" not in cur else {}
            for x in values:
                if isinstance(x, dict):
                    key, k = str(x.get("id") or "note"), 2
                    while key in cur:
                        key, k = f"{x.get('id') or 'note'}_{k}", k + 1
                    cur[key] = x
            self.fixes.append(f"ADD on map {prop} -> map entries")
            self.d.set(id, prop, cur)
            return
        if prop not in self.lists and len(values) == 1:      # a single-valued property: set it
            self.fixes.append(f"ADD on single-valued {prop} -> SET")
            self.d.set(id, prop, values[0])
            return
        if n is not None:                                     # keep value ids unique with what is there
            old = {x.get("id") for x in n["props"].get(prop) or [] if isinstance(x, dict)}
            for x in values:
                if isinstance(x, dict) and x.get("id"):
                    self._props({"_": [x]})
                    base, k = x["id"], 2
                    while x["id"] in old:
                        x["id"], k = f"{base}_{k}", k + 1
                    old.add(x["id"])
        self.d.add(id, prop, *values)

    def SET(self, id, prop, value, *evs, **kw) -> None:
        value = copy.deepcopy(value)                         # a value dict shared by several records (see N)
        for k in ("ev", "evs", "evidence"):                  # SET(..., ev="7.3")
            x = kw.pop(k, None)
            if x is not None:
                evs = evs + (tuple(x) if isinstance(x, (list, tuple)) else (x,))
        if kw:
            self.fixes.append(f"SET({id}, {prop}): extra args {list(kw)} ignored")
        n = self.d.nodes.get(self.d.rid(id))
        if prop in self.lists and not isinstance(value, (list, tuple)):
            # SET(id, "result_values", V(...)) on a list property: one more entry, never a replacement of the list;
            # SET(id, "result_values", {"cu_pct": V(...), ...}) a map of values: one entry per key (id = key)
            self.fixes.append(f"SET({id}, {prop}) on a list property -> ADD")
            if isinstance(value, dict) and "status" not in value:
                vals = [{**v, "id": v.get("id") or k} for k, v in value.items() if isinstance(v, dict)]
                if vals:
                    self.ADD(id, prop, *vals)
                return
            self.ADD(id, prop, value)
            return
        if prop in self.lists and n is not None and isinstance(n["props"].get(prop), list) and n["props"][prop]:
            # SET(id, "result_values", [...]) on a list that has entries (from another section, or a loop that SETs
            # one row at a time): merge by id, a same-id entry replaced, the others kept. Never a wipe of the list.
            new = [x for x in self._props({prop: list(value)})[prop] if x is not None]
            ids = {x.get("id") for x in new if isinstance(x, dict) and x.get("id")}
            kept = [x for x in n["props"][prop] if not (isinstance(x, dict) and x.get("id") in ids)]
            self.fixes.append(f"SET({id}, {prop}) on a list with {len(n['props'][prop])} entries -> merged by id")
            self.d.set(id, prop, kept + new, *self._evs(evs))
            return
        if isinstance(value, str) and not value.strip():
            self.fixes.append(f"SET({id}, {prop}): empty text skipped")
            return
        new = self._props({prop: value})[prop]
        if n is not None and isinstance(new, dict) and isinstance(n["props"].get(prop), dict) \
                and "status" not in new and "status" not in n["props"][prop]:
            new = {**n["props"][prop], **new}         # a map (conditions, settings): add keys, keep the others
            self.fixes.append(f"SET({id}, {prop}): merged into the existing map")
            self.d.set(id, prop, new, *self._evs(evs))
            return
        self.d.set(id, prop, self._props({prop: value})[prop], *self._evs(evs))

    def GAP(self, kind, records, *evs, about, context="", consequence="") -> str:
        kind = self.GAP_KIND.get(kind, kind)
        return self.d.gap(kind, list(records), *self._evs(evs), about=about, context=context, consequence=consequence)

    def HEADER(self, title, description) -> None:
        self.d.header(title=title[:40], description=description,
                      stewardship={**self.d.doc["graph"].get("stewardship", {}), "autonomy_level": "A3"})

    GAP_KIND = {"ambiguous_in_source": "ambiguous_source_information", "ambiguous": "ambiguous_source_information",
                "not_stated_in_source": "absent_source_information", "absent": "absent_source_information",
                "missing": "absent_source_information", "unmodeled": "missing_concept"}

    def allowed(self, label) -> set:
        spec = self.d.spec["nodes"]
        out = set(self.d.spec["common"]["node"].get("properties") or {})
        for lab in [label] + list((spec.get(label) or {}).get("ancestors") or []):
            out |= set((spec.get(lab) or {}).get("properties") or {})
        return out

    def repair(self) -> None:
        """Mechanical repairs before the check (each one logged in self.fixes):
        - a property the label does not declare -> a text in the record's `unmodeled` list (SCALE's own place for
          context the schema cannot express);
        - a value whose `target` is not a record id -> `unresolved_target` with the text;
        - an empty unit -> "1" on a number, removed on a text value."""
        ids = {n["id"] for n in self.d.doc["nodes"]}
        labels = {n["id"]: n["label"] for n in self.d.doc["nodes"]}
        for n in self.d.doc["nodes"]:
            p = n["props"]
            ok = self.allowed(n["label"])
            for k in [k for k in p if k not in ok and k not in ("evidence",)]:
                v = p.pop(k)
                txt = v.get("text_value") if isinstance(v, dict) and "text_value" in v else (
                    f"{v.get('value')} {v.get('unit', '')}".strip() if isinstance(v, dict) and "value" in v else
                    json.dumps(v, ensure_ascii=False, default=str)[:300] if not isinstance(v, str) else v)
                p.setdefault("unmodeled", []).append(f"{k}: {txt}")
                self.fixes.append(f"{n['id']}: undeclared {k} -> unmodeled")

            def walk(x):
                if isinstance(x, dict):
                    if x.get("status") == "present":
                        t = x.get("target")
                        if isinstance(t, str) and labels.get(t) in ("StructureModel", "Computation", "Model"):
                            x.pop("target")         # a value is OF a species/reaction, not of the model it was computed on
                            x.setdefault("unresolved_target", f"{x.get('id', 'value')} (on {t.replace(self.d.prefix, '')})")
                            self.fixes.append(f"{n['id']}: target {t[-30:]} is a {labels[t]} -> unresolved_target")
                        elif isinstance(t, str) and t not in ids:
                            x.pop("target")
                            x.setdefault("unresolved_target", t.replace(self.d.prefix, ""))
                            self.fixes.append(f"{n['id']}: target {t[-30:]} -> unresolved_target")
                        if x.get("unit") == "":
                            if "value" in x:
                                x["unit"] = "1"
                            else:
                                x.pop("unit")
                    for v in x.values():
                        walk(v)
                elif isinstance(x, list):
                    for v in x:
                        walk(v)
            walk({k: v for k, v in p.items() if k != "evidence"})
        byid = {n["id"]: n for n in self.d.doc["nodes"]}
        uses = {}
        for e in self.d.doc["links"]:
            if e.get("type") == "USES_MODEL" and byid.get(e["source"], {}).get("label") in ("Computation", "Analysis"):
                uses.setdefault(e["target"], e["source"])
        for e in self.d.doc["links"]:
            es = self.d.spec["edges"].get(e.get("type")) or {}
            src = byid.get(e.get("source"))
            if src and es.get("from") and src["label"] not in es["from"] and src["label"] == "Model" and e["source"] in uses:
                self.fixes.append(f"{e['type']} from Model {e['source'][-30:]} -> its Computation")
                e["source"] = uses[e["source"]]
            t = e.get("target")
            if isinstance(t, str) and t not in byid and t.replace(self.d.prefix, "").startswith("species/"):
                slug = t.replace(self.d.prefix, "").split("/", 1)[1]
                lab = KIND_LABEL.get("species")
                if lab:
                    self.d.node(slug and f"species/{slug}", lab, name=slug.upper().replace("-", " "),
                                note="created by code: referenced by the curation but not written as a record")
                    byid[t] = self.d.nodes[t]
                    self.fixes.append(f"species/{slug}: referenced, created")
        ids = set(byid)
        refre = re.compile(r"^(?:%s)?[a-z]+/[a-z0-9_.-]+$" % re.escape(self.d.prefix))
        for e in self.d.doc["links"]:                 # reference lists on links (differs_in ...) naming no record
            for k, v in list((e.get("props") or {}).items()):
                if isinstance(v, list) and v and all(isinstance(i, str) for i in v):
                    bad = [i for i in v if refre.match(i) and (k == "differs_in" or  # differs_in holds property paths, not record ids
                           (i if i.startswith(self.d.prefix) else self.d.prefix + i) not in ids)]
                    if bad:
                        e["props"][k] = [i for i in v if i not in bad]
                        if not e["props"][k]:
                            e["props"].pop(k)
                        e["props"]["note"] = "; ".join(([e["props"]["note"]] if e["props"].get("note") else [])
                                                       + [f"{k}: {', '.join(bad)}"])
                        self.fixes.append(f"{e.get('id')}: unresolved {k} -> note")

        def unvar(x, rid):
            if isinstance(x, dict):
                if isinstance(x.get("variable"), str) and x.get("status") == "present" and x["variable"] not in ids:
                    x.setdefault("note", "")
                    x["note"] = (x["note"] + "; " if x["note"] else "") + f"variable: {x.pop('variable').replace(self.d.prefix, '')}"
                    self.fixes.append(f"{rid}: unresolved variable -> note")
                for v in x.values():
                    unvar(v, rid)
            elif isinstance(x, list):
                for v in x:
                    unvar(v, rid)
        for n in self.d.doc["nodes"]:
            unvar({k: v for k, v in n["props"].items() if k != "evidence"}, n["id"])

    def namespace(self) -> dict:
        return {k: getattr(self, k) for k in ("E", "V", "T", "NR", "C", "R", "N", "L", "ADD", "SET", "GAP", "HEADER")}
