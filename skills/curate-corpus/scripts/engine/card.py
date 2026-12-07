"""The schema card every model call carries: `scale graph describe --domain catalysis` (the whole schema, a few
hundred thousand characters of JSON) compressed into one text a model reads once. Every label and edge with its
properties' types and short definitions, the value and evidence fields, the quantity kinds and the catalysis
checklist; ontology mappings and long prose are dropped. The labels and edges a catalysis paper usually needs get
their properties in full, the rest one line each (`scale graph describe <Label>` gives the rest).

Built from the schema the scale command holds, so it follows the schema version; cached per run folder.
"""
import json
import subprocess

import env

# labels and edges given in full (the rest one line each): the ones curated catalysis papers use most, and their
# parents (a label also has its parents' properties)
CORE_LABELS = {
    'Analysis', 'Catalyst', 'CatalystSample', 'CatalystState', 'CatalyticTest', 'Characterization',
    'ChemicalSpecies', 'Claim', 'Computation', 'Dataset', 'Electrode', 'Electrolyte', 'ElementaryStep',
    'Experiment', 'Feed', 'Hypothesis', 'Institution', 'Instrument', 'LightSource', 'Material', 'Mechanism',
    'Model', 'ObjectOfStudy', 'Operation', 'Preparation', 'Procedure', 'ProcedureStep', 'ProcessUnit', 'Reaction',
    'Reactor', 'ReferenceElectrode', 'Sample', 'Source', 'Treatment', 'Variable'}
FULL_EXTRA = ['StructureModel', 'Software', 'Method', 'TimeSeries', 'ElectrochemicalCell', 'Descriptor']
CORE_EDGES = {
    'ABOUT', 'AUTHORED_BY', 'CATALYZES', 'CHARACTERIZES', 'CONTRADICTS', 'CONTROL_FOR', 'DETECTS', 'EVALUATES',
    'EXAMINES', 'FEEDS_INTO', 'HAS_COMPONENT', 'HAS_ELEMENTARY_STEP', 'HAS_INPUT', 'HAS_PART', 'HAS_PARTICIPANT',
    'HAS_PHASE', 'HAS_REACTION_ORDER', 'HAS_VARIABLE', 'ILLUMINATED_BY', 'INHIBITED_BY', 'OF_REACTION', 'PART_OF',
    'PREPARED_FROM', 'PRODUCES', 'REACHED_BY', 'REPORTED_IN', 'SUPPORTS', 'TESTS', 'TREATED_BY', 'USES_CATALYST',
    'USES_ELECTRODE', 'USES_INSTRUMENT'}
DESC = 70


def short(text, n):
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def prop_line(name, spec, n):
    typ, _, desc = str(spec).partition(" — ")
    return f"  {name}: {typ}" + (f" — {short(desc, n)}" if desc and n else "")


def own(labels, name):
    """The properties a label declares itself (not inherited from a parent shown elsewhere)."""
    props = labels[name].get("properties") or {}
    inherited = set()
    for parent in labels[name].get("is_a") or []:
        if parent in labels:
            inherited |= set(labels[parent].get("properties") or {})
    return {k: v for k, v in props.items() if k not in inherited}


def cases(entry):
    out = []
    for c in entry.get("when") or []:
        cond = {k: v for k, v in c.items() if k not in ("must", "should", "edges")}
        e = c.get("edges") or {}
        out.append(f"    when {json.dumps(cond, separators=(',', ':'))}: must {c.get('must') or []}"
                   f" should {c.get('should') or []}"
                   + (f" edges must {e.get('must') or []} should {e.get('should') or []}" if e else ""))
    return out


def build() -> str:
    core_l, core_e = set(CORE_LABELS), CORE_EDGES
    raw = subprocess.run(env.scale_cmd() + ["graph", "describe", "--domain", "catalysis"],
                         capture_output=True, text=True, check=True).stdout
    d = json.loads(raw)
    labels, edges, check = d["labels"], d["edges"], d["checklist"]
    o = [f"# scale-catal {d['schema_version']} schema card (catalysis checklist)",
         "",
         "Generated from `scale graph describe --domain catalysis`; mappings and long prose dropped. A property's full",
         "contract: `scale graph describe <Label> --domain catalysis | grep -A2 <property>`.",
         "Types: `value` = a value object (fields below); `enum[a|b]`; `list[...]`; `ref` = a record id.",
         "",
         "## Value object fields",
         ", ".join(map(str, d["value_fields"])),
         "",
         "## Evidence item fields",
         ", ".join(map(str, d["evidence_fields"])),
         "",
         "## Quantity kinds (kind: dimensions | compared by)"]
    for k, v in sorted(d["quantity_kinds"].items()):
        o.append(f"{k}: {','.join(v.get('dimensions') or [])}"
                 + (f" | {','.join(v['compared_by'])}" if v.get("compared_by") else ""))
    def is_core(name, core):
        return core is None or name in core

    if core_l is not None:              # parents of core labels are core too (their properties are inherited)
        for name in list(core_l):
            core_l |= set((labels.get(name) or {}).get("is_a") or [])
        rest = sorted(n for n in labels if n not in core_l)
        o += ["", "## Other labels (one line each; `scale graph describe <Label> --domain catalysis` before using one)"]
        for name in rest:
            L = labels[name]
            o.append(f"- {name}" + (f" (is_a {', '.join(L['is_a'])})" if L.get("is_a") else "")
                     + f": {short(L.get('description') or '', 160)}")
    o += ["", "## Labels", "(own properties only; a label also has its parents' properties)"]
    for name in sorted(labels):
        if not is_core(name, core_l):
            continue
        L = labels[name]
        head = f"### {name}" + (f" (is_a {', '.join(L['is_a'])})" if L.get("is_a") else "")
        o += ["", head, short(L.get("description") or "", 3 * DESC or 200)]
        if L.get("required"):
            o.append(f"  required: {L['required']}")
        if L.get("fixed"):
            o.append(f"  fixed: {json.dumps(L['fixed'], separators=(',', ':'))}")
        o += [prop_line(k, v, DESC) for k, v in own(labels, name).items()]
        c = (check.get("labels") or {}).get(name)
        if c:
            e = c.get("edges") or {}
            o.append(f"  CHECKLIST must {c.get('must') or []} should {c.get('should') or []}"
                     f" edges must {e.get('must') or []} should {e.get('should') or []}")
            o += cases(c)
    o += ["", "## Edges (TYPE: from -> to; properties)"]
    for name in sorted(edges):
        E = edges[name]
        frm, to = E.get("from") or [], E.get("to") or []
        span = lambda xs: "|".join(xs) if len(xs) <= 8 else "|".join(xs[:8]) + f"|…(+{len(xs) - 8})"
        o.append(f"{name}: {span(frm)} -> {span(to)}"
                 + (f" — {short(E['description'], DESC)}" if E.get("description") and DESC else ""))
        if is_core(name, core_e):
            o += [prop_line(k, v, DESC) for k, v in (E.get("properties") or {}).items()]
        elif E.get("properties"):
            o.append(f"  properties: {', '.join(E['properties'])}")
        c = (check.get("edges") or {}).get(name)
        if c:
            o.append(f"  CHECKLIST must {c.get('must') or []} should {c.get('should') or []}")
            o += cases(c)
    o = [x for x in o if not x.startswith("    when ")]     # the checklist's conditional cases: too long for every call
    i = next(k for k, x in enumerate(o) if x.startswith("## Edges"))
    add = ["## More labels (full)"]
    for name in FULL_EXTRA:
        if name in labels:
            add.append(f"### {name} (is_a {', '.join(labels[name].get('is_a') or [])})")
            add += [prop_line(k, v, 90) for k, v in own(labels, name).items()]
    o = o[:i] + add + [""] + o[i:]
    return "\n".join(o)


def text(cache_dir) -> str:
    """The card, built once per run folder (work/engine/card.md)."""
    f = cache_dir / "card.md"
    if not f.exists():
        cache_dir.mkdir(parents=True, exist_ok=True)
        f.write_text(build())
    return f.read_text()
