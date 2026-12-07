"""Last mechanical pass on the merged graph, driven by `scale source check` errors (no model call).

Each repair is one the check message itself prescribes, and each is logged:
- "a <kind> is counted for a species: name it (target) or say the source does not identify it (unresolved_target)":
  the species whose slug is a token of the value id (yield_nh3_... -> species/nh3) when exactly one matches, else
  unresolved_target "not identified in the figure/text";
- "its target X is a <Label>, but ... what the source does not identify is an unresolved_target": the target moves
  to unresolved_target;
- "property P is not declared for this type": the content moves to the record's `unmodeled` list;
- "result_refs[i]: expected an object": "test/x" -> {"record": "<prefix>test/x"};
- "<map>.<key>: expected an object": the bare item becomes a value object (unit from a key suffix, else "not stated");
- "a result entry names its variable" or a unit outside the variable's quantity contract (a count on an energy
  variable): a Variable is created from the value id (quantity_kind = the id's last words)
  and named on the value.

    fixgraph.py <graph.json>     (rewrites it; prints the fixes as JSON)
"""
import collections
import json
import re
import subprocess
import tempfile
import sys
from pathlib import Path

import env  # noqa: E402


SYMS = sorted(["mol", "mmol", "umol", "µmol", "nmol", "g", "mg", "kg", "h", "min", "s", "ma", "a", "cm", "m", "mm",
               "nm", "v", "mv", "ev", "%", "degree", "ppm", "l", "ml", "k", "c", "pa", "bar", "å", "f", "j", "kj"],
              key=len, reverse=True)


def _unit_text(u):
    u = (u or "").lower().replace(" ", "").replace("cm−2", "cm-2").replace("cm^-2", "cm-2").replace("cm2", "cm-2")
    u = u.replace("cm-2", "/cm2").replace("//", "/")
    u = re.sub(r"vs\.?.*$", "", u)
    return {"°": "degree", "deg": "degree", "degrees": "degree", "°2θ": "degree", "degree2θ": "degree"}.get(u, u)


def canon_unit(u):
    """'mol/(g*h)', 'mol h-1 g-1' and 'mol g^-1 h^-1' -> the same sorted factor list; unknown text stays as is."""
    raw = (u or "").lower().replace("−", "-").replace("^", "").replace("·", " ").replace("*", " ")
    raw = re.sub(r"vs\.?.*$", "", raw).strip()
    num, _, den = raw.partition("/")
    out = collections.Counter()
    for part, sign in ((num, 1), (den.replace("(", " ").replace(")", " "), -1)):
        s = part.replace(" ", "")
        while s:
            for sym in SYMS:
                if s.startswith(sym):
                    s = s[len(sym):]
                    m = re.match(r"-?\d+", s)
                    e = int(m.group()) if m else 1
                    s = s[m.end():] if m else s
                    out[sym] += sign * e
                    break
            else:
                return _unit_text(u)
    return " ".join(f"{k}{v}" for k, v in sorted(out.items()) if v)


def check(folder: Path) -> dict:
    r = subprocess.run(env.scale_cmd() + ["source", "check", str(folder), "--derive-links"], capture_output=True, text=True,
                       cwd=tempfile.gettempdir())
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {"ok": False, "errors": [], "raw": (r.stdout + r.stderr)[-1500:]}


def _value(rec: dict, path: str):
    """'result_values.j_x' -> the value dict with that id (or index) in that list property."""
    prop, _, vid = path.partition(".")
    lst = rec["props"].get(prop) or []
    for x in lst:
        if isinstance(x, dict) and x.get("id") == vid:
            return x
    if vid.isdigit() and int(vid) < len(lst) and isinstance(lst[int(vid)], dict):
        return lst[int(vid)]
    return None


def _all_values(rec: dict) -> list:
    """Every value object of a record: single values, the values of lists and of maps (conditions)."""
    out = []
    for x in (rec.get("props") or {}).values():
        items = x if isinstance(x, list) else list(x.values()) if isinstance(x, dict) and "status" not in x else [x]
        out += [v for v in items if isinstance(v, dict) and "status" in v]
    return out


def _at(rec: dict, path: str):
    """'conditions.current_density_4' (a map key), 'result_values.j_x' (a list item by id) or 'result_values[2]'
    -> that value of the record, else None."""
    m = re.match(r"^(\w+)(?:\[(\d+)\]|\.([\w.-]+))?$", path)
    if not m:
        return None
    x = (rec.get("props") or {}).get(m.group(1))
    if m.group(2) is not None:
        return x[int(m.group(2))] if isinstance(x, list) and int(m.group(2)) < len(x) else None
    if m.group(3) is None:
        return x
    if isinstance(x, dict):
        return x.get(m.group(3))
    if isinstance(x, list):
        return next((v for v in x if isinstance(v, dict) and v.get("id") == m.group(3)), None)
    return None


# labels with a `conditions` map (map of values, any unit)
COND_LABELS = {"Analysis", "CatalystState", "CatalyticTest", "Characterization", "Computation", "Experiment",
               "Preparation", "Procedure", "ProcedureStep", "ThermalContributionAnalysis", "Treatment"}


def fix(gpath: Path, errors: list) -> list:
    g = json.loads(gpath.read_text())
    byid = {n["id"]: n for n in g["nodes"]} | {e["id"]: e for e in g["links"]}
    pre = next((m.group(1) for n in g["nodes"] for m in [re.match(r"^(.*/)(?:var|test|comp|species)/[^/]+$", n["id"])] if m), "")
    species = {n["id"].rsplit("/", 1)[1]: n["id"] for n in g["nodes"] if n["label"] == "ChemicalSpecies"}
    fixes = []
    drop_links = set()
    uses_model = {}                                   # Model id -> the Computation that USES_MODEL it
    for x in g["links"]:
        if x.get("type") == "USES_MODEL":
            uses_model.setdefault(x["target"], x["source"])
    for e in errors:
        rid, msg = e.get("record", ""), e.get("message", "")
        rec = byid.get(rid)
        if rec is None:
            continue
        m = re.match(r"^id '([^']+)' names \d+ values of the record \(([^)]*)\): an id names one value", msg)
        if m:                                          # two values of a record under one id: each gets its own id
            taken = {str(x.get("id")) for x in _all_values(rec) if x.get("id")}
            for path in [p.strip() for p in m.group(2).split(",")][1:]:
                v = _at(rec, path)
                if isinstance(v, dict) and v.get("id") == m.group(1):
                    k = 2
                    while f"{m.group(1)}_{k}" in taken:
                        k += 1
                    v["id"] = f"{m.group(1)}_{k}"
                    taken.add(v["id"])
                    fixes.append(f"{rid[-30:]}: {path} id {m.group(1)!r} -> {v['id']!r} (an id names one value)")
            continue
        m = re.match(r"^(\w+)\[(\d+)\]: (\{.*\}) is not one of \[(.*)\]$", msg)
        lst = rec["props"].get(m.group(1)) if m else None
        if isinstance(lst, list) and int(m.group(2)) < len(lst) and isinstance(lst[int(m.group(2))], dict):
            # a list of enum words given as a text value ("[irregular, rod]"): the words themselves
            allowed = re.findall(r"'([^']+)'", m.group(4))
            i = int(m.group(2))
            x = lst.pop(i)
            txt = str(x.get("text_value") or x.get("as_reported") or "")
            words = [re.sub(r"[\s-]+", "_", w.strip(" '\"").lower()) for w in re.split(r"[,;/]|\band\b", txt.strip(" []"))]
            keep = [w for w in words if w in allowed and w not in lst]
            if not keep and txt.strip(" []") and "other" in allowed:
                keep = ["other"]
                rec["props"].setdefault("unmodeled", []).append(f"{m.group(1)}: {txt.strip(' []')}")
            for k, w in enumerate(keep):
                lst.insert(i + k, w)
            if not lst:
                rec["props"].pop(m.group(1))
            fixes.append(f"{rid[-30:]}: {m.group(1)}[{i}] text {txt[:30]!r} -> {keep}")
            continue
        m = re.match(r"^(\w+)\.([\w-]+): unit '([^']*)' is dimensionless \(1\), not a dimension of \1 .*: the \1 contract", msg)
        lst = rec["props"].get(m.group(1)) if m else None
        if m and isinstance(lst, list) and rec.get("label") == "CatalyticTest":
            # a dimensionless efficiency (%) under a product-per-energy list (energy_yield): a result of the run, not
            # an energy yield; it moves to result_values with what it was recorded as
            i = next((k for k, x in enumerate(lst) if isinstance(x, dict) and x.get("id") == m.group(2)), None)
            if i is not None:
                v = lst.pop(i)
                v["note"] = "; ".join(x for x in (v.get("note"), f"recorded as {m.group(1)}; the unit is {m.group(3)!r}") if x)
                rec["props"].setdefault("result_values", []).append(v)
                if not lst:
                    rec["props"].pop(m.group(1))
                fixes.append(f"{rid[-30:]}: {m.group(1)}.{m.group(2)} in {m.group(3)!r} -> result_values")
                continue
        m = re.match(r"missing required property '(\w+)'", msg)
        cond = (rec.get("props") or {}).get("conditions")
        if m and isinstance(cond, dict) and m.group(1) in cond:   # a record field a helper put among the conditions
            rec["props"][m.group(1)] = cond.pop(m.group(1))
            fixes.append(f"{rid[-30:]}: {m.group(1)} moved out of conditions")
            continue
        m = re.match(r"^(\w+)(?:\.([\w-]+)|\[(\d+)\]): unit '[^']*' is \w+ \([^)]*\), not a dimension of (\w+) .*: the \4 contract", msg)
        if m:                                         # the unit is the paper's; the variable it names is of another kind
            lst = rec["props"].get(m.group(1))
            v = (lst.get(m.group(2)) if isinstance(lst, dict) and m.group(2) else
                 lst[int(m.group(3))] if isinstance(lst, list) and m.group(3) and int(m.group(3)) < len(lst) else None)
            var = byid.get((v or {}).get("variable") or "")
            if v is not None and var is not None and (var.get("props") or {}).get("quantity_kind") == m.group(4):
                v.pop("variable")
                v["note"] = "; ".join(x for x in (v.get("note"), f"variable {var['id'].rsplit('/', 1)[-1]} "
                                                  f"({m.group(4)}) dropped: the unit is not of that kind") if x)
                fixes.append(f"{rid[-30:]}: {m.group(1)} variable of kind {m.group(4)} dropped (unit of another kind)")
                continue
        m = re.match(r"^(\w+): unit '([^']*)' is [^,]*, not a dimension of \1 .*: the \1 contract", msg)
        num = rec["props"].get(m.group(1)) if m else None
        if isinstance(num, dict) and ("value" in num or "lower" in num) and rec.get("label") in COND_LABELS:
            # a number in a unit of another kind (an areal gas flow in sccm cm-2 as flow_rate) stays a value: a
            # condition of the record under its own name (conditions take any unit), as the paper printed it
            v = rec["props"].pop(m.group(1))
            key = m.group(1) + ("_per_area" if re.search(r"(?:cm|m)(?:-2|\^-2|−2|2\b)", m.group(2)) else "_as_printed")
            cond = rec["props"].setdefault("conditions", {})
            if isinstance(cond, dict) and key not in cond:
                cond[key] = v
                fixes.append(f"{rid[-30:]}: {m.group(1)} in unit {m.group(2)!r} (not of its kind) -> conditions.{key}")
                continue
            rec["props"][m.group(1)] = v              # no room under conditions: the rule below keeps it as text
        if m and isinstance(rec["props"].get(m.group(1)), dict):   # a single value whose printed unit is of another kind
            v = rec["props"].pop(m.group(1))                     # (an areal gas flow in sccm cm-2 as flow_rate): kept as text
            txt = f"{m.group(1)}: {v.get('as_reported') or v.get('value')} {v.get('unit', '')}".strip()
            if v.get("definition") or v.get("note"):
                txt += f" ({v.get('definition') or v.get('note')})"
            rec["props"].setdefault("unmodeled", []).append(txt)
            fixes.append(f"{rid[-30:]}: {m.group(1)} in unit {m.group(2)!r} (not of its kind) -> unmodeled")
            continue
        m = re.match(r"^(\w+): unit '([^']*)' is [^,]*, not a dimension of (\w+) .*: the \3 contract", msg)
        if m and "source" in rec and isinstance(rec["props"].get(m.group(1)), dict):
            v = rec["props"][m.group(1)]                 # a link's value in a unit of another kind (10 wt% as a
            txt = f"{v.get('as_reported') or v.get('value')} {v.get('unit', '')}".strip()   # concentration): links have
            rec["props"][m.group(1)] = {k: x for k, x in {               # no unmodeled list, so it stays as text
                "status": "present", "text_value": txt, "evidence_ids": v.get("evidence_ids"),
                "note": f"unit {m.group(2)!r} is not a {m.group(3)} unit: kept as printed text"}.items() if x}
            fixes.append(f"{rid[-30:]}: {m.group(1)} in unit {m.group(2)!r} (not of its kind) -> text value")
            continue
        m = re.match(r"^(\w+)\.([\w.-]+)\.(\w+): expected a non-empty string$", msg)
        if m and isinstance(rec["props"].get(m.group(1)), dict):
            x = rec["props"][m.group(1)].get(m.group(2))    # an empty field (note, definition) inside a map value
            if isinstance(x, dict) and not str(x.get(m.group(3)) or "").strip():
                x.pop(m.group(3), None)
                fixes.append(f"{rid[-30:]}: {m.group(1)}.{m.group(2)} empty {m.group(3)} removed")
                continue
        m = re.match(r"^(\w+)\[(\d+)\]: expected a non-empty string$", msg)
        if m and isinstance(rec["props"].get(m.group(1)), list):
            lst = rec["props"][m.group(1)]                  # a list of texts holding a placeholder or value object
            i = int(m.group(2))
            if i < len(lst):
                x = lst.pop(i)
                txt = (x.get("text_value") or x.get("as_reported")) if isinstance(x, dict) else str(x or "").strip()
                if txt:
                    lst.insert(i, str(txt))
                elif not lst:
                    rec["props"].pop(m.group(1))
                fixes.append(f"{rid[-30:]}: {m.group(1)}[{i}] not a text -> " + ("its text" if txt else "removed"))
                continue
        m = re.match(r"^(partial_current_density|current_density)(?:\.([\w-]+)|\[(\d+)\]): unit '([^']*)' is electric_current", msg)
        if m:                                          # a current in A on a current-density property: a current, kept as
            lst = rec["props"].get(m.group(1))         # a condition of the run (the applied cell current), not a density
            if isinstance(lst, dict) and m.group(2) in lst:
                v = lst.pop(m.group(2))
                key = m.group(2)
            elif isinstance(lst, list) and m.group(3) and int(m.group(3)) < len(lst):
                v = lst.pop(int(m.group(3)))
                key = str(v.get("id") or f"current_{m.group(3)}")
            elif isinstance(lst, list) and m.group(2):     # a list item named by its value id
                i = next((k for k, x in enumerate(lst) if isinstance(x, dict) and x.get("id") == m.group(2)), None)
                v = lst.pop(i) if i is not None else None
                key = m.group(2)
            else:
                v = None
            if isinstance(v, dict):
                v.pop("target", None)
                v["note"] = "; ".join(x for x in (v.get("note"), f"recorded as {m.group(1)}; the unit is a current") if x)
                rec["props"].setdefault("conditions", {})[key] = v
                if not rec["props"].get(m.group(1)):
                    rec["props"].pop(m.group(1), None)
                fixes.append(f"{rid[-30:]}: {m.group(1)} in {m.group(4)} -> conditions.{key}")
                continue
        m = re.match(r"^(\w+)\[\d+\]: expected an object$", msg)
        if m and isinstance(rec["props"].get(m.group(1)), list):     # a None (or bare word) in a list of values
            lst = rec["props"][m.group(1)]
            bad = [x for x in lst if not isinstance(x, dict)]
            rec["props"][m.group(1)] = [x for x in lst if isinstance(x, dict)]
            words = [str(x) for x in bad if x not in (None, "")]
            if words:
                rec["props"].setdefault("unmodeled", []).append(f"{m.group(1)}: {'; '.join(words)[:200]}")
            fixes.append(f"{rid[-30:]}: {m.group(1)}: {len(bad)} non-value entries removed")
            continue
        m = re.match(r"^(\w+)(?:\[(\d+)\])?: its target (\S+) is a Variable, but the species", msg)
        if m:                                         # a variable written as the target: it is the value's variable,
            x = rec["props"].get(m.group(1))          # and the product it counts is not one species
            v = x[int(m.group(2))] if isinstance(x, list) and m.group(2) and int(m.group(2)) < len(x) else \
                x if isinstance(x, dict) else None
            var = byid.get(m.group(3))
            if isinstance(v, dict) and v.get("target") == m.group(3):
                v.pop("target")
                v.setdefault("variable", m.group(3))
                v["unresolved_target"] = str((var or {}).get("props", {}).get("name") or m.group(3).rsplit("/", 1)[-1])
                fixes.append(f"{rid[-30:]}: {m.group(1)} target (a Variable) -> variable + unresolved_target")
                continue
        m = re.match(r"^id '([^']+)' names \d+ values of the record \(", msg)
        if m:                                         # one id on values of two properties: the later ones renamed
            seen = False
            for k, x in rec["props"].items():
                for v in (x if isinstance(x, list) else x.values() if isinstance(x, dict) and "status" not in x
                          else [x]):
                    if isinstance(v, dict) and v.get("id") == m.group(1):
                        if seen:
                            v["id"] = f"{m.group(1)}_{k}"
                            fixes.append(f"{rid[-30:]}: duplicate id {m.group(1)} in {k} -> {v['id']}")
                        seen = True
            continue
        m = re.match(r"^(\w+): expected an integer$", msg)
        if m and isinstance(rec["props"].get(m.group(1)), (dict, str, float)):
            x = rec["props"][m.group(1)]                # an integer property given as a value object or text
            v = x.get("value") if isinstance(x, dict) else x
            try:
                iv = int(float(v))
                ok = float(v) == iv
            except (TypeError, ValueError):
                ok = False
            if ok:
                rec["props"][m.group(1)] = iv
                fixes.append(f"{rid[-30:]}: {m.group(1)} -> {iv}")
            else:
                rec["props"].pop(m.group(1))
                rec["props"].setdefault("unmodeled", []).append(f"{m.group(1)}: {json.dumps(x, ensure_ascii=False)[:200]}")
                fixes.append(f"{rid[-30:]}: {m.group(1)} (not an integer) -> unmodeled")
            continue
        m = re.match(r"^(\w+): (\{.*\}) is not one of \[(.*)\]$", msg)
        if m and isinstance(rec["props"].get(m.group(1)), dict):
            x, allowed = rec["props"][m.group(1)], re.findall(r"'([^']*)'", m.group(3))
            st = x.get("status")                        # an enum given as a value object: its status or its word
            word = x.get("text_value") if isinstance(x.get("text_value"), str) else None
            pick = st if st in allowed else word if word in allowed else None
            if pick:
                rec["props"][m.group(1)] = pick
                fixes.append(f"{rid[-30:]}: {m.group(1)} value object -> {pick!r}")
            else:
                rec["props"].pop(m.group(1))
                rec["props"].setdefault("unmodeled", []).append(f"{m.group(1)}: {json.dumps(x, ensure_ascii=False)[:200]}")
                fixes.append(f"{rid[-30:]}: {m.group(1)} value object off the enum -> unmodeled")
            continue
        m = re.match(r"^(\w+) fixes (\w+) = '([^']*)'; got '([^']*)'", msg)
        if m and rec.get("label") == m.group(1):     # a label's fixed value: the label decides it
            rec["props"][m.group(2)] = m.group(3)
            fixes.append(f"{rid[-30:]}: {m.group(2)} {m.group(4)!r} -> {m.group(3)!r} (fixed by {m.group(1)})")
            continue
        m = re.match(r"^(\w+_status) (\w+) has no [\w ]+ link that says so$", msg)
        if m and rec["props"].get(m.group(1)) == m.group(2):   # a status no link supports: kept as the curator's note
            rec["props"].pop(m.group(1))
            rec["props"].setdefault("unmodeled", []).append(f"{m.group(1)}: {m.group(2)} (no linked test or argument)")
            fixes.append(f"{rid[-30:]}: {m.group(1)} {m.group(2)} without a link -> unmodeled")
            continue
        if re.match(r"^an? \w+ link joins a record to itself$", msg) and rec in g["links"]:
            drop_links.add(rid)        # X VARIANT_OF X says nothing (and is a one-record cycle)
            fixes.append(f"{rid[-30:]}: {rec.get('type')} from a record to itself dropped")
            continue
        m = re.match(r"^target '([^']*)' does not resolve", msg)
        if m and rec in g["links"] and re.fullmatch(r".*/-?[\d.]+", m.group(1)):
            drop_links.add(rid)        # a link whose target is a bare number (a value written as a link) goes
            fixes.append(f"{rid[-30:]}: link to {m.group(1).rsplit('/', 1)[1]!r} dropped (target is a number)")
            continue
        m = re.match(r"^[\w.\[\]-]+\.variable: reference '([^']+)' does not resolve", msg)
        if m:
            vid = m.group(1)
            if vid not in byid:      # a Variable named but never declared: declare it (kind from its id)
                slug = vid.rsplit("/", 1)[1]
                n = {"id": vid, "label": "Variable", "props": {
                    "name": slug.replace("-", " "), "scale": "quantitative",
                    "quantity_kind": re.sub(r"[^a-z0-9]+", "_", slug.lower()).strip("_"), "origin": "curated",
                    "note": "created by code: values name this variable but no record declared it"}}
                g["nodes"].append(n)
                byid[vid] = n
                fixes.append(f"variable {slug} declared (named by values)")
            continue
        m = re.match(r"^(\w+) (source|target) must be \[.*\], got (\w+)", msg)
        if m and rec in g["links"]:
            end = m.group(2)
            if m.group(3) == "Model" and end == "source" and uses_model.get(rec["source"]):
                rec["source"] = uses_model[rec["source"]]      # a model's conclusion is its computation's
                fixes.append(f"{rid[-30:]}: {m.group(1)} re-sourced from the Model to its Computation")
            else:
                drop_links.add(rid)
                fixes.append(f"{rid[-30:]}: {m.group(1)} with a {m.group(3)} {end} dropped (type not allowed)")
            continue
        m = re.match(r"^(\w+): expected an object", msg)
        if m and isinstance(rec["props"].get(m.group(1)), list) and rec["props"][m.group(1)] \
                and all(isinstance(x, dict) for x in rec["props"][m.group(1)]):
            vals = rec["props"][m.group(1)]               # several values on a single-valued property: the first
            rec["props"][m.group(1)] = vals[0]           # stays, the others go to the note with their definitions
            rest = "; ".join(f"{x.get('value')} {x.get('unit', '')} ({x.get('definition', '')})".strip() for x in vals[1:])
            rec["props"]["note"] = "; ".join(filter(None, [rec["props"].get("note"), f"{m.group(1)} also: {rest}"]))
            fixes.append(f"{rid[-30:]} {m.group(1)}: {len(vals)} values on a single-valued property -> first kept")
            continue
        m = re.match(r"^([\w.\[\]-]+)\.bound: '(\w+)' is not one of", msg)
        if m:
            v = rec["props"]
            for part in re.findall(r"[\w-]+|\[\d+\]", m.group(1)):
                v = (v[int(part[1:-1])] if part.startswith("[") and isinstance(v, list) else
                     v.get(part) if isinstance(v, dict) else None)
                if v is None:
                    break
            if isinstance(v, dict):
                w = m.group(2).lower()
                v["bound"] = "lower" if w in ("above", "over", "greater", "min", "minimum", "more", "exceeds") else \
                    "upper" if w in ("below", "under", "less", "max", "maximum", "within") else None
                if v["bound"] is None:
                    v.pop("bound")
                fixes.append(f"{rid[-30:]} {m.group(1)}.bound {w!r} -> {v.get('bound')}")
            continue
        m = re.match(r"^(\w+): expected an object", msg)
        if m and isinstance(rec["props"].get(m.group(1)), (str, int, float)):
            txt = str(rec["props"].pop(m.group(1)))      # a map of values written as plain text: the text as a note
            rec["props"]["note"] = "; ".join(filter(None, [rec["props"].get("note"), f"{m.group(1)}: {txt}"]))
            fixes.append(f"{rid[-30:]} {m.group(1)}: text -> note")
            continue
        m = re.match(r"^(\w+): expected a number", msg)
        if m and isinstance(rec["props"].get(m.group(1)), dict):
            v = rec["props"][m.group(1)]               # a plain-number property written as a value object
            x = v.get("value")
            if isinstance(x, (int, float)):
                if "fraction" in m.group(1) and str(v.get("unit")).strip() == "%" :
                    x = x / 100
                rec["props"][m.group(1)] = x
                fixes.append(f"{rid[-30:]} {m.group(1)}: value object -> its number {x:g}")
            else:
                rec["props"].pop(m.group(1))
                fixes.append(f"{rid[-30:]} {m.group(1)}: no number -> removed")
            continue
        m = re.match(r"^([\w.\[\]-]+)\.uncertainty: expected a number", msg)
        if m:                                         # uncertainty written as a value object: its number
            v = rec["props"]
            for part in re.findall(r"[\w-]+|\[\d+\]", m.group(1)):
                v = (v[int(part[1:-1])] if part.startswith("[") and isinstance(v, list) else
                     v.get(part) if isinstance(v, dict) else None)
                if v is None:
                    break
            if isinstance(v, dict) and isinstance(v.get("uncertainty"), dict):
                u = v["uncertainty"].get("value")
                if isinstance(u, (int, float)):
                    v["uncertainty"] = u
                else:
                    v.pop("uncertainty")
                fixes.append(f"{rid[-30:]} {m.group(1)}: uncertainty object -> its number")
            continue
        m = re.match(r"^(\w+)\[(\d+)\]\.status: '(not_detected|absent|not_observed)' is not one of", msg)
        if m:                                         # an absent signal with no detection limit: a statement, not a value
            lst = rec["props"].get(m.group(1)) or []
            i = int(m.group(2))
            if i < len(lst) and isinstance(lst[i], dict):
                v = lst.pop(i)
                txt = "; ".join(str(x) for x in (v.get("definition") or v.get("id"), v.get("note"),
                                                 f"not detected (at {v.get('value')} {v.get('unit', '')})".strip()) if x)
                rec["props"].setdefault("unmodeled", []).append(f"{m.group(1)}: {txt}")
                fixes.append(f"{rid[-30:]} {m.group(1)}[{i}]: {m.group(3)} value -> unmodeled statement")
            continue
        if msg == "missing required property 'statement'" and rec.get("label") in ("Claim", "Hypothesis"):
            um = rec["props"].get("unmodeled") or []      # a statement parked in unmodeled, else the record's name
            hit = next((u for u in um if isinstance(u, str) and u.startswith("statement: ")), None)
            if hit:
                um.remove(hit)
            st = hit[len("statement: "):] if hit else rec["props"].get("name")
            if st:
                rec["props"]["statement"] = st
                fixes.append(f"{rid[-30:]} statement <- {'unmodeled entry' if hit else 'name'}")
            continue
        m = re.match(r"^(\w+)\[(\d+)\]: reference '([^']*)' does not resolve$", msg)
        if m and isinstance(rec["props"].get(m.group(1)), list) and m.group(3) in rec["props"][m.group(1)]:
            lst = rec["props"][m.group(1)]                # a list of references naming a record nobody wrote
            lst.remove(m.group(3))
            if not lst:
                rec["props"].pop(m.group(1))
            if "source" not in rec:                       # records keep the name as text; links have no unmodeled list
                rec["props"].setdefault("unmodeled", []).append(f"{m.group(1)}: {m.group(3).rsplit('/', 1)[-1]}")
            fixes.append(f"{rid[-30:]} {m.group(1)}: unresolved {m.group(3).rsplit('/', 2)[-2:]} dropped")
            continue
        m = re.match(r"^segments\[(\d+)\]\.(\w+): expected an object$", msg)
        if m and isinstance(rec["props"].get("segments"), list):   # a word held in a segment ("pause"): a text value
            seg = rec["props"]["segments"][int(m.group(1))] if int(m.group(1)) < len(rec["props"]["segments"]) else None
            if isinstance(seg, dict) and m.group(2) in seg and not isinstance(seg[m.group(2)], dict):
                ev = [e.get("id") for e in rec["props"].get("evidence") or [] if isinstance(e, dict) and e.get("id")][:1]
                seg[m.group(2)] = {"status": "present", "text_value": str(seg[m.group(2)]), **({"evidence_ids": ev} if ev else {})}
                fixes.append(f"{rid[-30:]} segments[{m.group(1)}].{m.group(2)} -> text value")
                continue
        if msg == "a dynamic operation names its varied_quantities":
            keys = []                                     # the quantities its own segments hold, else the time pattern
            for seg in rec["props"].get("segments") or []:
                for k in (seg if isinstance(seg, dict) else {}):
                    if k not in keys and k not in ("duration", "time", "label", "name", "note", "pause", "reaction"):
                        keys.append(k)
            rec["props"]["varied_quantities"] = keys or ["operating state (on/off, as the segments describe)"]
            fixes.append(f"{rid[-30:]} varied_quantities <- {rec['props']['varied_quantities']}")
            continue
        if msg == "missing required property 'availability'":
            rec["props"]["availability"] = "not_reported"   # whether the data are deposited: the paper did not say
            fixes.append(f"{rid[-30:]} availability <- not_reported")
            continue
        m = re.match(r"^(\w+)(?:\.([\w-]+)|\[(\d+)\])?: lower exceeds upper$", msg)
        if m:                                          # a range printed high to low ("-0.2 to -1.0 V"): bounds swapped
            v = rec["props"].get(m.group(1))
            if isinstance(v, dict) and m.group(2):
                v = v.get(m.group(2))
            elif isinstance(v, list) and m.group(3):
                v = v[int(m.group(3))] if int(m.group(3)) < len(v) else None
            if isinstance(v, dict) and "lower" in v and "upper" in v:
                v["lower"], v["upper"] = v["upper"], v["lower"]
                fixes.append(f"{rid[-30:]} {m.group(1)}: range bounds swapped (printed high to low)")
                continue
        if msg == "missing required property 'claim_kind'" and rec.get("label") == "Claim":
            rec["props"]["claim_kind"] = "finding"      # the generic kind; the curator gave none
            fixes.append(f"{rid[-30:]} claim_kind <- finding (none given)")
            continue
        if msg == "missing required property 'action'" and rec.get("label") == "ProcedureStep":
            txt = f"{rec['props'].get('name', '')} {rec['props'].get('method', '')}".lower()
            act = next((a for k, a in (("sonicat", "sonicate"), ("drop-cast", "deposit"), ("deposit", "deposit"),
                                       ("coat", "coat"), ("centrifug", "centrifuge"), ("wash", "wash"),
                                       ("dry", "dry"), ("anneal", "heat"), ("heat", "heat"), ("stir", "stir"),
                                       ("mix", "mix"), ("dissolv", "dissolve"), ("add", "add")) if k in txt), "other")
            rec["props"]["action"] = act
            fixes.append(f"{rid[-30:]} action <- {act} (from the step's name/method)")
            continue
        m = re.match(r"^(\w+)\[(\d+)\]\.target: reference '(.*/species/([a-z0-9-]+))' does not resolve", msg)
        if m and m.group(3) not in byid:              # a value names one species nobody wrote (a figure reader's row):
            lst = rec["props"].get(m.group(1)) or []  # its record, cited by the value's own evidence (a target is one
            i = int(m.group(2))                       # identified species, never unresolved_target)
            v = lst[i] if i < len(lst) and isinstance(lst[i], dict) else {}
            evs = [dict(e) for e in rec["props"].get("evidence", []) if e.get("id") in (v.get("evidence_ids") or [])]
            for k, e in enumerate(evs, 1):
                e["id"] = f"e{k}"
            n = {"id": m.group(3), "label": "ChemicalSpecies",
                 "props": {"name": m.group(4).replace("-", " "), "evidence": evs,
                           "note": "created by code: a value names this species and no record was written for it"}}
            g["nodes"].append(n)
            byid[n["id"]] = n
            fixes.append(f"{rid[-30:]}: {m.group(1)}[{i}].target species/{m.group(4)} -> record made")
            continue
        m = re.match(r"^(\w+)\[(\d+)\]\.relative_to: reference '([^']+)' does not resolve", msg)
        if m:                                         # a value field ref to a non-species/material: keep it as text
            lst = rec["props"].get(m.group(1)) or []
            i = int(m.group(2))
            if i < len(lst) and isinstance(lst[i], dict) and "relative_to" in lst[i]:
                ref = lst[i].pop("relative_to")
                lst[i]["note"] = "; ".join(x for x in (lst[i].get("note"), f"relative to {ref}") if x)
                fixes.append(f"{rid[-30:]} {m.group(1)}[{i}].relative_to {ref} -> note")
            continue
        m = re.match(r"^(\w+)(?:\[(\d+)\])?: a present value needs exactly one of", msg)
        if m:                                         # text written with a dummy number (V(0, "placeholder", text_value=))
            p = rec["props"].get(m.group(1))
            x = (p[int(m.group(2))] if m.group(2) and isinstance(p, list) and int(m.group(2)) < len(p) else p)
            if isinstance(x, dict) and x.get("text_value") and any(k in x for k in ("value", "lower", "upper")):
                for k in ("value", "lower", "upper", "unit", "uncertainty"):
                    x.pop(k, None)
                fixes.append(f"{rid[-30:]} {m.group(1)}: text value keeps its text, dummy number dropped")
            continue
        m = re.match(r"^a TESTS outcome '(\w+)' cites evidence or result_refs", msg)
        if m and rec in g["links"] and rec.get("source") in byid:
            rec["props"]["result_refs"] = [{"record": rec["source"]}]   # the testing record is the result
            fixes.append(f"{rid[-30:]}: TESTS {m.group(1)} -> result_refs its source")
            continue
        m = re.match(r"^(\w+)\[(\d+)\]: a value needs a status", msg)
        if m:                                         # a value dict written without V(): a stated number is present
            lst = rec["props"].get(m.group(1)) or []
            i = int(m.group(2))
            if i < len(lst) and isinstance(lst[i], dict):
                lst[i]["status"] = "present"
                fixes.append(f"{rid[-30:]} {m.group(1)}[{i}]: status <- present")
            continue
        m = re.match(r"^id '([^']+)' names \d+ values of the record \((.*)\)", msg)
        if m:                                         # one id on several values: the first keeps it; a later list
            vid, seen, have = m.group(1), 0, set()    # entry gets a suffix, a later map entry its own map key
            for p in rec["props"].values():
                for x in (p if isinstance(p, list) else p.values() if isinstance(p, dict) else []):
                    if isinstance(x, dict) and x.get("id"):
                        have.add(x["id"])
            for path in [q.strip() for q in m.group(2).split(",")]:
                field, _, key = path.partition(".")
                val = rec["props"].get(field)
                targets = []
                if isinstance(val, list):
                    targets = [v for v in val if isinstance(v, dict) and v.get("id") == vid]
                elif isinstance(val, dict) and isinstance(val.get(key), dict) and val[key].get("id") == vid:
                    targets = [val[key]]
                for v in targets:
                    seen += 1
                    if seen == 1:
                        continue
                    k = re.sub(r"[^a-z0-9_]+", "_", key.lower()).strip("_") if isinstance(val, dict) else ""
                    if not k or k in have:
                        k, i = f"{vid}_{seen}", seen + 1
                        while k in have:
                            k, i = f"{vid}_{i}", i + 1
                    v["id"] = k
                    have.add(k)
                    fixes.append(f"{rid[-30:]} {path}: duplicate id {vid} -> {k}")
            continue
        m = re.match(r"^(\w+)\.(\d+): a result entry has an id", msg)
        if m:
            v = _value(rec, f"{m.group(1)}.{m.group(2)}")
            if v is not None and not v.get("id"):
                base = re.sub(r"[^a-z0-9]+", "_", str(v.get("variable") or v.get("definition") or "value")
                              .rsplit("/", 1)[-1].lower())[:40].strip("_") or "value"
                have = {x.get("id") for x in rec["props"].get(m.group(1)) or [] if isinstance(x, dict)}
                k, i = base, 2
                while k in have:
                    k, i = f"{base}_{i}", i + 1
                v["id"] = k
                fixes.append(f"{rid[-30:]} {m.group(1)}.{m.group(2)}: id -> {k}")
            continue
        m = re.match(r"^(\w+\.[\w.-]+): a \w+ is counted for a species: name it", msg)
        if m:
            v = _value(rec, m.group(1))
            if v is not None and "target" not in v and "unresolved_target" not in v:
                toks = set(re.split(r"[_\-]", str(v.get("id", ""))))
                hit = [sid for slug, sid in species.items() if slug in toks or slug.replace("-", "") in toks]
                if len(hit) == 1:
                    v["target"] = hit[0]
                else:
                    v["unresolved_target"] = "not identified in the source"
                fixes.append(f"{rid[-30:]} {m.group(1)}: target -> {v.get('target', 'unresolved')}")
            continue
        m = re.match(r"^(\w+\.[\w.-]+): its target (\S+) is a \w+, but .*unresolved_target", msg)
        if m:
            v = _value(rec, m.group(1))
            if v is not None and v.get("target"):
                v["unresolved_target"] = v.pop("target").replace(pre, "")
                fixes.append(f"{rid[-30:]} {m.group(1)}: target -> unresolved_target")
            continue
        m = re.match(r"^property '(\w+)' is not declared for this type", msg)
        src = next((byid.get(x["source"]) for x in g["links"] if m and x.get("type") == "HAS_OUTPUT"
                    and x.get("target") == rid), None)
        if m and src is not None and isinstance(rec["props"].get(m.group(1)), list):
            # values put on a TimeSeries/Dataset belong to the test that HAS_OUTPUT it
            vals = rec["props"].pop(m.group(1))
            need = {i for x in vals if isinstance(x, dict) for i in x.get("evidence_ids") or []}
            have_ev = {e.get("id") for e in src["props"].get("evidence") or [] if isinstance(e, dict)}
            for e in rec["props"].get("evidence") or []:      # the evidence items those values name move along
                if isinstance(e, dict) and e.get("id") in need and e.get("id") not in have_ev:
                    src["props"].setdefault("evidence", []).append(e)
            old = src["props"].setdefault(m.group(1), [])
            ids = {x.get("id") for x in old if isinstance(x, dict)}
            for x in vals:
                if isinstance(x, dict) and x.get("id") in ids:
                    x["id"] = f"{x['id']}_{rid.rsplit('/', 1)[1].replace('-', '_')}"
                old.append(x)
            fixes.append(f"{rid[-30:]}: {m.group(1)} -> its producer {src['id'][-30:]}")
            continue
        if (m and m.group(1) == "result_values" and rec.get("label") == "Model"
                and isinstance(rec["props"].get("result_values"), list)):
            # a Model's numbers (fitted parameters, posterior means) are its `parameters` map
            pm = rec["props"].setdefault("parameters", {})
            for x in rec["props"].pop("result_values"):
                if not isinstance(x, dict):
                    continue
                k = re.sub(r"[^a-z0-9_]", "_", str(x.get("id") or f"p{len(pm)}").lower())
                while k in pm:
                    k += "_b"
                pm[k] = {kk: x[kk] for kk in ("status", "value", "unit", "evidence_ids", "uncertainty",
                                              "uncertainty_kind", "as_reported", "text_value", "lower", "upper") if kk in x}
                if x.get("definition"):
                    rec["props"].setdefault("unmodeled", []).append(f"parameters.{k}: {x['definition']}")
            fixes.append(f"{rid[-30:]}: result_values -> parameters (Model)")
            continue
        if m and m.group(1) in rec.get("props", {}) and "source" in rec and "target" in rec:
            x = rec["props"].pop(m.group(1))            # a link has no unmodeled list: the content goes
            fixes.append(f"{rid[-30:]}: undeclared {m.group(1)} on a link dropped: "
                         + json.dumps(x, ensure_ascii=False, default=str)[:200])
            continue
        if m and m.group(1) in rec.get("props", {}):
            x = rec["props"].pop(m.group(1))
            rec["props"].setdefault("unmodeled", []).append(
                f"{m.group(1)}: " + json.dumps(x, ensure_ascii=False, default=str)[:600])
            fixes.append(f"{rid[-30:]}: undeclared {m.group(1)} -> unmodeled")
            continue
        m = re.match(r"^(\w+)\[(\d+)\]\.(unresolved_target: expected a non-empty string|target: reference None does not resolve)", msg)
        if m:
            lst = rec["props"].get(m.group(1)) or []
            i = int(m.group(2))
            if i < len(lst) and isinstance(lst[i], dict):
                lst[i].pop("target", None)
                lst[i]["unresolved_target"] = "not identified in the source"
                fixes.append(f"{rid[-30:]}: {m.group(1)}[{i}] empty target -> unresolved_target")
            continue
        m = re.match(r"^(source|target) '([^']+)' does not resolve", msg)
        if m and rec in g["links"]:
            drop_links.add(rid)                     # a link to a record nobody created
            fixes.append(f"{rid[-30:]}: link with unknown {m.group(1)} {m.group(2).rsplit('/', 1)[-1]} dropped")
            continue
        m = re.match(r"^(\w+): reference '([^']+)' does not resolve", msg)
        if m and m.group(1) in rec.get("props", {}):
            ref = m.group(2)
            if not ref.startswith(pre) and pre + ref in byid:
                rec["props"][m.group(1)] = pre + ref
                fixes.append(f"{rid[-30:]}: {m.group(1)} -> prefixed id")
            else:                                    # a record nobody created: the text goes to unmodeled
                x = rec["props"].pop(m.group(1))
                if rec in g["links"]:
                    rec["props"]["note"] = (str(rec["props"].get("note") or "") + f" {m.group(1)}: {x}").strip()
                else:
                    rec["props"].setdefault("unmodeled", []).append(f"{m.group(1)}: {x}")
                fixes.append(f"{rid[-30:]}: {m.group(1)} (unresolved {ref.rsplit('/', 1)[-1]}) -> unmodeled")
            continue
        m = re.match(r"^(\w+)\.(\w+): id '([^']+)' is not snake_case", msg)
        if m and isinstance(rec["props"].get(m.group(1)), dict):
            x = rec["props"][m.group(1)].get(m.group(2))
            if isinstance(x, dict) and x.get("id") == m.group(3):
                x["id"] = re.sub(r"[^a-z0-9_]", "_", m.group(3).lower())
                fixes.append(f"{rid[-30:]}: id {m.group(3)} -> {x['id']}")
            continue
        m = re.match(r"^(\w+)\[(\d+)\]\.(\w+): expected a non-empty string", msg)
        if m:
            lst = rec["props"].get(m.group(1)) or []
            i = int(m.group(2))
            if i < len(lst) and isinstance(lst[i], dict) and not str(lst[i].get(m.group(3)) or "").strip():
                lst[i].pop(m.group(3), None)
                fixes.append(f"{rid[-30:]}: {m.group(1)}[{i}] empty {m.group(3)} removed")
            continue
        m = re.match(r"^(\w+): key '([a-z]{1,2})' does not match \^\[A-Z\]\[a-z\]\?\$", msg)
        if m and isinstance(rec["props"].get(m.group(1)), dict) and m.group(2) in rec["props"][m.group(1)]:
            mp = rec["props"][m.group(1)]                # element symbols: 'h' -> 'H', 'cu' -> 'Cu'
            mp[m.group(2).capitalize()] = mp.pop(m.group(2))
            fixes.append(f"{rid[-30:]}: {m.group(1)} key {m.group(2)} -> {m.group(2).capitalize()}")
            continue
        m = re.match(r"^unit: '([^']*)' is .*not a dimension of .* the (\w+) contract", msg)
        if m and rec.get("label") == "Variable":
            # the Variable's quantity_kind contradicts its own printed unit: the kind is renamed from the variable id
            old_qk = rec["props"].get("quantity_kind")
            rec["props"]["quantity_kind"] = re.sub(r"[^a-z0-9]+", "_", rid.rsplit("/", 1)[1].lower()).strip("_")
            rec["props"]["note"] = (str(rec["props"].get("note") or "") + f" quantity_kind was {old_qk!r}; its unit "
                                    f"{m.group(1)!r} does not fit that contract (code)").strip()
            fixes.append(f"{rid[-30:]}: quantity_kind {old_qk} -> {rec['props']['quantity_kind']}")
            continue
        m = re.match(r"^(\w+): expected a list$", msg)
        if m and m.group(1) in rec.get("props", {}):
            rec["props"][m.group(1)] = [rec["props"][m.group(1)]]
            fixes.append(f"{rid[-30:]}: {m.group(1)} -> a list of one")
            continue
        m = re.match(r"^(\w+): expected a non-empty string$", msg)
        if m and m.group(1) in rec.get("props", {}):
            x = rec["props"].pop(m.group(1))       # empty, or a value object where a plain string is declared
            txt = x.get("text_value") or x.get("as_reported") if isinstance(x, dict) else str(x or "").strip()
            if txt:
                rec["props"].setdefault("unmodeled", []).append(f"{m.group(1)}: {txt}")
            fixes.append(f"{rid[-30:]}: {m.group(1)} (not a plain string) -> " + ("unmodeled" if txt else "removed"))
            continue
        m = re.match(r"^(\w+)\[(\d+)\]: expected an object", msg)
        if m:
            lst = rec["props"].get(m.group(1)) or []
            i = int(m.group(2))
            if i < len(lst) and isinstance(lst[i], str):
                lst[i] = {"record": lst[i] if lst[i].startswith(pre) else pre + lst[i]}
                fixes.append(f"{rid[-30:]}: {m.group(1)}[{i}] -> record_ref")
            continue
        m = re.match(r"^(\w+)\.(\w+): expected an object", msg)
        if m and isinstance(rec["props"].get(m.group(1)), dict) and m.group(2) in rec["props"][m.group(1)]:
            x = rec["props"][m.group(1)][m.group(2)]        # a bare item in a map of value objects
            suf = m.group(2).rsplit("_", 1)[-1].lower()
            unit = {"ev": "eV", "k": "K", "nm": "nm", "pct": "%", "percent": "%", "h": "h", "s": "s"}.get(suf, "not stated")
            rec["props"][m.group(1)][m.group(2)] = (
                {"status": "present", "value": x, "unit": unit, "as_reported": str(x)}
                if isinstance(x, (int, float)) and not isinstance(x, bool) else {"status": "present", "text_value": str(x)})
            fixes.append(f"{rid[-30:]}: {m.group(1)}.{m.group(2)} -> value object")
            continue
        m = re.match(r"^(\w+\.[\w.-]+): (?:a result entry names its variable|unit .* not a dimension of .* contract)", msg)
        if m:
            v = _value(rec, m.group(1))
            if v is not None and (not v.get("variable") or "contract" in msg):
                words = [w for w in str(v.get("id", "value")).split("_") if w and not re.search(r"\d", w)]
                qk = "_".join(words[-2:]) or "value"
                vid = f"{pre}var/auto-{qk.replace('_', '-')}"
                if vid not in byid:
                    n = {"id": vid, "label": "Variable", "props": {
                        "name": qk.replace("_", " "), "scale": "quantitative", "quantity_kind": qk, "origin": "curated",
                        "note": "created by code: a result value named no variable"}}
                    if v.get("unit"):
                        n["props"]["unit"] = v["unit"]
                    g["nodes"].append(n)
                    byid[vid] = n
                v["variable"] = vid
                fixes.append(f"{rid[-30:]} {m.group(1)}: variable -> {vid.replace(pre, '')}")
    if drop_links:
        g["links"] = [x for x in g["links"] if x["id"] not in drop_links]
    gpath.write_text(json.dumps(g, indent=1, ensure_ascii=False))
    return fixes


def units(gpath: Path) -> list:
    """Unit spelling of every present number (figure rows included): the same normalization api.V applies."""
    sys.path.insert(0, str(Path(__file__).parent))
    from api import norm_unit
    g = json.loads(gpath.read_text())
    fixes = []

    def walk(x, rid):
        if isinstance(x, dict):
            if x.get("status") == "present" and isinstance(x.get("value"), (int, float)) and isinstance(x.get("unit"), str):
                u2 = norm_unit(x["unit"]) if x["unit"].strip() else "1"
                if u2 != x["unit"]:
                    fixes.append(f"{rid[-30:]}: unit {x['unit']!r} -> {u2!r}")
                    x["unit"] = u2
            for v in x.values():
                walk(v, rid)
        elif isinstance(x, list):
            for v in x:
                walk(v, rid)
    for r in g["nodes"] + g["links"]:
        walk({k: v for k, v in (r.get("props") or {}).items() if k != "evidence"}, r["id"])

    # one spelling per variable: units that differ only by a printed subscript word (g vs gcat, cm-2 vs cm-2geo)
    # take the more specific spelling, which the source prints (an axis printed "mol g_cat-1 h-1")

    def bare(u):      # same dimension and order-free spelling once subscripts are dropped ("mol h^-1 g^-1")
        return canon_unit(re.sub(r"(?<=[A-Za-z])(cat|geo|ecsa|metal)(?=[\s^\-]|$)", "", u.replace("^", "")))

    def specific(u):
        return bool(re.search(r"(?<=[A-Za-z])(cat|geo|ecsa|metal)(?=[\s^\-]|$)", u))
    byvar = {}

    def collect(x):
        if isinstance(x, dict):
            if x.get("status") == "present" and isinstance(x.get("unit"), str) and x.get("variable"):
                byvar.setdefault(x["variable"], []).append(x)
            for v in x.values():
                collect(v)
        elif isinstance(x, list):
            for v in x:
                collect(v)
    for r in g["nodes"] + g["links"]:
        collect({k: v for k, v in (r.get("props") or {}).items() if k != "evidence"})
    nodes = {n["id"]: n for n in g["nodes"]}
    for vid, xs in byvar.items():
        groups = {}
        for x in xs:
            groups.setdefault(bare(x["unit"]), set()).add(x["unit"])
        for b, us in groups.items():
            spec = sorted(u for u in us if specific(u))
            if len(us) > 1 and spec:
                best = max(spec, key=lambda u: sum(1 for x in xs if x["unit"] == u))
                for x in xs:
                    if bare(x["unit"]) == b and x["unit"] != best:
                        fixes.append(f"{vid[-30:]}: unit {x['unit']!r} -> {best!r} (one spelling per variable)")
                        x["unit"] = best
                vn = nodes.get(vid)
                if vn and bare(str(vn["props"].get("unit", ""))) == b:
                    vn["props"]["unit"] = best
    gpath.write_text(json.dumps(g, indent=1, ensure_ascii=False))
    return fixes


def ecsa(gpath: Path) -> list:
    """An ECSA-normalized current filed under the geometric (partial_)current_density property moves to
    result_values with an ECSA Variable, as the reference graphs record it; otherwise the ec checks compare it
    with geometric totals."""
    g = json.loads(gpath.read_text())
    pre = next((m.group(1) for n in g["nodes"] for m in [re.match(r"^(.*/)(?:var|test|comp)/[^/]+$", n["id"])] if m), "")
    nodes = {n["id"]: n for n in g["nodes"]}
    fixes = []
    for n in g["nodes"]:
        p = n.get("props") or {}
        for prop in ("partial_current_density", "current_density"):
            val = p.get(prop)
            items = val if isinstance(val, list) else [val]
            keep, moved = [], []
            for v in items:
                txt = " ".join(str(v.get(k, "")) for k in ("id", "definition", "variable", "unit")).lower() \
                    if isinstance(v, dict) else ""
                (moved if re.search(r"ecsa|electrochemical(ly)? active surface", txt) else keep).append(v)
            if not moved:
                continue
            slug = "jnh3-ecsa" if prop == "partial_current_density" else "j-ecsa"
            vid = pre + "var/" + slug
            if vid not in nodes:
                nodes[vid] = {"id": vid, "label": "Variable", "props": {
                    "name": ("partial current density" if prop == "partial_current_density" else "current density")
                            + " normalized to ECSA", "quantity_kind": prop, "scale": "quantitative",
                    "unit": moved[0].get("unit") or "mA cm-2"}}
                g["nodes"].append(nodes[vid])
            rv = p.get("result_values") or []
            have = {x.get("id") for x in rv if isinstance(x, dict)}
            for v in moved:
                v["variable"] = vid
                k, i = v.get("id") or slug.replace("-", "_"), 2
                while k in have:
                    k, i = f"{v.get('id')}_{i}", i + 1
                v["id"] = k
                have.add(k)
                rv.append(v)
                fixes.append(f"{n['id'][-30:]} {prop}.{k}: ECSA-normalized -> result_values ({slug})")
            p["result_values"] = rv
            if isinstance(val, list):
                p[prop] = keep
            else:
                p.pop(prop)
            if isinstance(val, list) and not keep:
                p.pop(prop)
    if fixes:
        gpath.write_text(json.dumps(g, indent=1, ensure_ascii=False))
    return fixes


MAP_PROPS = ("settings", "conditions", "parameters", "properties", "results", "composition", "outcomes")


def unwrap_maps(gpath: Path) -> list:
    """A value that was wrapped key by key as if it were a map ({"status": {"status": .., "text_value": "present"},
    "text_value": {.., "text_value": "<text>"}, ...}) -> the value itself. The schema check cannot even read it."""
    import ast
    g = json.loads(gpath.read_text())
    fixes = []

    def walk(x, where):
        if isinstance(x, dict):
            st = x.get("status")
            if isinstance(st, dict) and "text_value" in st and \
                    sum(isinstance(v, dict) and "status" in v for v in x.values()) >= 3:
                def un(k, v):                       # each wrapped field -> its own text (a number stays a number)
                    if not isinstance(v, dict):
                        return v
                    if "text_value" in v:
                        t = v["text_value"]
                        if k in ("value", "lower", "upper", "uncertainty"):
                            try:
                                return float(t)
                            except (TypeError, ValueError):
                                return t
                        return t
                    return v.get("value")
                inner = {k: un(k, v) for k, v in x.items()}
                inner = {k: v for k, v in inner.items() if v is not None}
                inner["status"] = "present"
                ev = inner.get("evidence_ids")
                if isinstance(ev, str):
                    try:
                        inner["evidence_ids"] = list(ast.literal_eval(ev))
                    except (ValueError, SyntaxError):
                        inner.pop("evidence_ids")
                x.clear()
                x[str(inner.get("id") or "note")] = inner   # it stood where a map of values goes: one entry of it
                fixes.append(f"{where}: value wrapped as a map -> map entry 'note'")
                return
            for k, v in x.items():
                walk(v, f"{where}/{k}")
        elif isinstance(x, list):
            for v in x:
                walk(v, where)
    for n in g["nodes"] + g["links"]:
        p = n.get("props", {})
        walk(p, n["id"][-30:])                  # first: a wrapped value inside a map entry becomes {"note": value} there,
        for k in MAP_PROPS:                     # which the map-in-map step below then lifts
            # a bare value where a map of values goes -> one entry of the map
            v = p.get(k)
            if isinstance(v, dict) and isinstance(v.get("status"), str) and ("value" in v or "text_value" in v):
                p[k] = {str(v.get("id") or "note"): v}
                fixes.append(f"{n['id'][-30:]}/{k}: a single value -> map entry")
            v = p.get(k)
            if isinstance(v, dict):                 # an entry that is itself a map of values (settings.note.dg) -> its
                for ek in [ek for ek, ev in v.items()   # entries move up; one already there is a duplicate
                           if isinstance(ev, dict) and "status" not in ev and ev
                           and all(isinstance(x, dict) and "status" in x for x in ev.values())]:
                    for ik, iv in v.pop(ek).items():
                        if ik not in v:
                            v[ik] = iv
                    fixes.append(f"{n['id'][-30:]}/{k}.{ek}: a map inside the map -> its entries")
    if fixes:
        gpath.write_text(json.dumps(g, indent=1, ensure_ascii=False))
    return fixes


def to_ma(v, unit):
    """A current (density) in mA (cm-2): A -> x1000, uA -> /1000; other units as they are."""
    u = str(unit or "").strip().lower().replace("µ", "u").replace("μ", "u")
    return v * 1000 if re.match(r"^a(\b|\s|/|$)", u) else (v / 1000 if re.match(r"^ua(\b|\s|/|$)", u) else v)


def pcd_off_ca(gpath: Path) -> list:
    """A partial current on a CA test that disagrees with that test's own total current x FE by > 15 % (the
    postcheck test) was not computed from that run: in a paper that plots partial current as LSV current x FE (a
    figure and its replot in the SI) it belongs on the catalyst's LSV record. Moved only when that LSV record exists."""
    import statistics
    g = json.loads(gpath.read_text())
    byid = {n["id"]: n for n in g["nodes"]}
    fixes = []
    for n in g["nodes"]:
        m = re.match(r"^(.*/)ca-([\w-]+?)-m\d+p\d+$", n["id"])
        if n["label"] != "CatalyticTest" or not m:
            continue
        lsv = byid.get(f"{m.group(1)}lsv-{m.group(2)}")
        p = n.get("props") or {}
        if not lsv or not isinstance(p.get("partial_current_density"), list):
            continue
        fe = {x.get("target"): x.get("value") for x in p.get("faradaic_efficiency") or []
              if isinstance(x, dict) and x.get("status") == "present"}
        totals = []
        cd = p.get("current_density")
        if isinstance(cd, dict) and cd.get("status") == "present":
            totals.append(to_ma(cd["value"], cd.get("unit")))
        for x in p.get("result_values") or []:
            var = str(x.get("variable") or "") + " " + str(x.get("id") or "")
            if isinstance(x, dict) and x.get("status") == "present" and re.search(r"current|j[-_]", var) \
                    and "partial" not in var and not x.get("target") and str(x.get("unit", "")).lower().startswith("ma"):
                totals.append(to_ma(x["value"], x.get("unit")))
        if not totals:
            continue
        jt = statistics.median(totals)
        keep, move = [], []
        for x in p["partial_current_density"]:
            ok = isinstance(x, dict) and x.get("status") == "present" and x.get("target") in fe \
                and isinstance(x.get("value"), (int, float))
            expect = abs(jt) * fe[x["target"]] / 100 if ok else 0
            got = abs(to_ma(x["value"], x.get("unit"))) if ok else 0
            if ok and expect and abs(got - expect) / max(got, expect) > 0.15:
                move.append(x)
            else:
                keep.append(x)
        if not move:
            continue
        p["partial_current_density"] = keep
        dest = lsv.setdefault("props", {}).setdefault("partial_current_density", [])
        have = {x.get("id") for x in dest if isinstance(x, dict)}
        src_ev = {e.get("id"): e for e in p.get("evidence") or [] if isinstance(e, dict)}
        dst_ev = lsv["props"].setdefault("evidence", [])
        for eid in {i for x in move for i in x.get("evidence_ids") or []}:     # each record cites its own evidence
            if eid in src_ev and eid not in {e.get("id") for e in dst_ev if isinstance(e, dict)}:
                dst_ev.append(dict(src_ev[eid]))
        for x in move:
            x = dict(x)
            x["note"] = "; ".join(t for t in (x.get("note"), f"moved from {n['id'].rsplit('/', 1)[-1]}: not that "
                                              f"CA test's total x FE; read off the catalyst's sweep") if t)
            while x.get("id") in have:
                x["id"] = x["id"] + "_lsv"
            have.add(x.get("id"))
            dest.append(x)
        fixes.append(f"{n['id'][-24:]}: {len(move)} partial current(s) -> {lsv['id'].rsplit('/', 1)[-1]}")
    if fixes:
        gpath.write_text(json.dumps(g, indent=1, ensure_ascii=False))
    return fixes


OP_PROPS = ("electrode_potential", "current_density", "cell_voltage")
NUM = re.compile(r"\d+(?:[.,]\d+)?")


def unprinted_runs(gpath: Path) -> list:
    """A CatalyticTest whose operating point (potential, current, voltage) is printed nowhere in its own evidence nor
    in any quote of the graph, and that holds no figure reading, is a run made up by stepping through a stated range ("-0.4 to -1.2 V" -> -0.5, -0.7
    ...): it is removed with its links. Runs the figures plot keep their figure readings and stay."""
    g = json.loads(gpath.read_text())
    drop, fixes = set(), []
    allnums = {abs(float(t.replace(",", "."))) for r in g["nodes"] + g["links"]
               for e in (r.get("props") or {}).get("evidence") or [] if isinstance(e, dict)
               for t in NUM.findall(e.get("quote", ""))}

    def printed(v, nums):
        return any(abs(v - u) <= 1e-6 * max(1, v) or abs(v * 1000 - u) <= 1e-3 or abs(v / 1000 - u) <= 1e-9
                   for u in nums)

    for n in g["nodes"]:
        p = n.get("props") or {}
        if n["label"] != "CatalyticTest":
            continue
        ev = {e.get("id"): e for e in p.get("evidence") or [] if isinstance(e, dict)}
        if any(e.get("kind") == "figure" for e in ev.values()):
            continue
        for k in OP_PROPS:
            x = p.get(k)
            if not (isinstance(x, dict) and x.get("status") == "present" and isinstance(x.get("value"), (int, float))):
                continue
            quotes = " ".join(ev[i].get("quote", "") for i in x.get("evidence_ids") or [] if i in ev)
            if not quotes:
                continue
            nums = {abs(float(t.replace(",", "."))) for t in NUM.findall(quotes)}
            v = abs(float(x["value"]))
            if not printed(v, nums) and not printed(v, allnums):    # printed elsewhere: a run the paper names
                drop.add(n["id"])
                fixes.append(f"{n['id'][-24:]}: {k} {x['value']} printed nowhere in its evidence and no figure "
                             f"reading: a run stepped through a range, removed")
            break
    if drop:
        g["nodes"] = [n for n in g["nodes"] if n["id"] not in drop]
        g["links"] = [l for l in g["links"] if l.get("source") not in drop and l.get("target") not in drop]
        gpath.write_text(json.dumps(g, indent=1, ensure_ascii=False))
    return fixes


RANGE_KEY = re.compile(r"range|upper|lower|_min\b|_max\b|min_|max_|start|end|from|_to\b|limit", re.I)


def range_bounds(gpath: Path) -> list:
    """Two value-level slips on runs. (1) A run condition that is an end of the range a series spans ("-0.7 to -1.5 V"
    on the -0.7 V run, "0.2-1.4 A cm-2" on the 0.2 A cm-2 run): a condition in the unit of the run's own operating
    point, named as a range end or limit, with another number, is removed. (2) A cathodic run whose potential the
    paper once prints without its minus ("~1.3 V vs. RHE") while the other runs are negative and "-1.3 V" is printed
    elsewhere: the sign as printed elsewhere."""
    g = json.loads(gpath.read_text())
    fixes = []
    quotes = " ".join(e.get("quote", "") for r in g["nodes"] + g["links"]
                      for e in (r.get("props") or {}).get("evidence") or [] if isinstance(e, dict))
    tests = [n for n in g["nodes"] if n["label"] == "CatalyticTest"]
    pots = [(n.get("props") or {}).get("electrode_potential") for n in tests]
    pots = [x["value"] for x in pots if isinstance(x, dict) and isinstance(x.get("value"), (int, float))]
    mostly_neg = len(pots) >= 3 and sum(1 for v in pots if v < 0) >= 0.75 * len(pots)
    changed = False
    for n in tests:
        p = n.get("props") or {}
        ops = {k: p[k] for k in OP_PROPS if isinstance(p.get(k), dict) and isinstance(p[k].get("value"), (int, float))}
        x = ops.get("electrode_potential")
        if x and mostly_neg and x["value"] > 0 and str(x.get("unit", "")).startswith("V"):
            v = x["value"]
            if re.search(r"[−\-–]\s?" + re.escape(f"{v:g}") + r"(?!\d)", quotes):
                x["value"] = -v
                x["note"] = "; ".join(filter(None, [x.get("note"), f"printed as {v:g} here; -{v:g} V as printed elsewhere"]))
                fixes.append(f"{n['id'][-24:]}: electrode_potential {v:g} -> -{v:g} (sign as printed elsewhere)")
                changed = True
        cond = p.get("conditions")
        if not isinstance(cond, dict) or "status" in cond:
            continue
        for key in list(cond):
            c = cond[key]
            if not (isinstance(c, dict) and isinstance(c.get("value"), (int, float)) and RANGE_KEY.search(key)):
                continue
            for k, o in ops.items():
                if str(o.get("unit")) == str(c.get("unit")) and abs(o["value"] - c["value"]) > 1e-9:
                    cond.pop(key)
                    fixes.append(f"{n['id'][-24:]}: conditions.{key} {c['value']:g} is a range end, not this run's "
                                 f"condition ({k} {o['value']:g}): removed")
                    changed = True
                    break
        if not cond:
            p.pop("conditions")
    if changed:
        gpath.write_text(json.dumps(g, indent=1, ensure_ascii=False))
    return fixes


ID_QUOTE = re.compile(r"[a-z][a-z0-9_]*/[\w.+-]+")


def id_quotes(gpath: Path) -> list:
    """Evidence whose quote is a record id ("test/eco2r-serp-10sccm": a record named where its sentence belongs) is
    replaced by that record's own evidence (its first text item, else its first item); dropped when the record has
    none or does not exist. Value evidence_ids on the record keep pointing at the replaced item."""
    g = json.loads(gpath.read_text())
    pre = next((n["id"].rsplit("/", 2)[0] for n in g["nodes"] if n["id"].count("/") >= 2), "")
    byid = {n["id"]: n for n in g["nodes"]}
    fixes, changed = [], False
    for r in g["nodes"] + g["links"]:
        evs = (r.get("props") or {}).get("evidence")
        if not isinstance(evs, list):
            continue
        keep, mod = [], False
        for e in evs:
            q = (e.get("quote") or "").strip() if isinstance(e, dict) else ""
            if not ID_QUOTE.fullmatch(q):
                keep.append(e)
                continue
            src = byid.get(q) or byid.get(f"{pre}/{q}") or next((n for k, n in byid.items() if k.endswith("/" + q)), None)
            cand = [x for x in ((src or {}).get("props") or {}).get("evidence") or [] if isinstance(x, dict)
                    and not ID_QUOTE.fullmatch((x.get("quote") or "").strip())]
            changed = mod = True
            if cand:
                new = dict(next((x for x in cand if x.get("kind") == "text"), cand[0]))
                new.pop("id", None)
                if e.get("id") and not any(isinstance(k, dict) and k.get("id") == e["id"] for k in keep):
                    new["id"] = e["id"]
                if not any(new.get("quote") == k.get("quote") for k in keep if isinstance(k, dict)):
                    keep.append(new)
                fixes.append(f"{r['id'][-24:]}: evidence quoting record id {q} -> that record's evidence")
            else:
                fixes.append(f"{r['id'][-24:]}: evidence quoting record id {q} dropped (no evidence to take)")
        if mod:
            used = {k.get("id") for k in keep if isinstance(k, dict) and k.get("id")}
            for k in keep:                             # ids unique within the record (taken evidence keeps none)
                if isinstance(k, dict) and not k.get("id") and any(isinstance(o, dict) and o.get("id") for o in keep):
                    j = 1
                    while f"e{j}" in used:
                        j += 1
                    k["id"] = f"e{j}"
                    used.add(k["id"])
            r["props"]["evidence"] = keep
    if changed:
        gpath.write_text(json.dumps(g, indent=1, ensure_ascii=False))
    return fixes


def range_dups(gpath: Path) -> list:
    """Both ends of a printed range written as two values (temp_low, temp_high), each turned into the same range by the
    range rule: one range kept per record property."""
    g = json.loads(gpath.read_text())
    fixes = []
    key = lambda v: (v.get("lower"), v.get("upper"), v.get("unit"), v.get("target"))
    rng = lambda v: isinstance(v, dict) and "value" not in v and isinstance(v.get("lower"), (int, float)) \
        and isinstance(v.get("upper"), (int, float))
    for n in g["nodes"]:
        for k, x in list(n["props"].items()):
            if isinstance(x, list):
                seen, keep = set(), []
                for v in x:
                    if rng(v) and key(v) in seen:
                        fixes.append(f"{n['id'][-30:]}: {k}.{v.get('id')} duplicate of a range already recorded: dropped")
                        continue
                    if rng(v):
                        seen.add(key(v))
                    keep.append(v)
                if len(keep) != len(x):
                    n["props"][k] = keep
            elif isinstance(x, dict) and k in ("conditions", "settings", "parameters", "properties"):
                seen = set()
                for kk in list(x):
                    v = x[kk]
                    if rng(v) and key(v) in seen:
                        del x[kk]
                        fixes.append(f"{n['id'][-30:]}: {k}.{kk} duplicate of a range already recorded: dropped")
                    elif rng(v):
                        seen.add(key(v))
    if fixes:
        gpath.write_text(json.dumps(g, indent=1, ensure_ascii=False))
    return fixes


def run(folder: Path, rounds: int = 3) -> tuple[dict, list]:
    gpath = next(folder.glob("*.graph.json"))
    allfix = range_dups(gpath) + id_quotes(gpath) + unprinted_runs(gpath) + range_bounds(gpath) + unwrap_maps(gpath) + ecsa(gpath) + units(gpath) + pcd_off_ca(gpath)
    res = check(folder)
    for _ in range(rounds):
        errs = res.get("errors") if isinstance(res.get("errors"), list) else []
        if res.get("ok") or not errs:
            break
        f = fix(gpath, errs)
        allfix += f
        if not f:
            break
        res = check(folder)
    return res, allfix


if __name__ == "__main__":
    res, f = run(Path(sys.argv[1]))
    print(json.dumps({"ok": res.get("ok"), "errors": len(res.get("errors") or []), "fixes": f}, indent=1))
