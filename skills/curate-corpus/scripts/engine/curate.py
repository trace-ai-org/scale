#!/usr/bin/env python3
"""First curation of one source with direct model calls (no agent loop): a curator model writes the records, a checker
model reads the values against their quotes. Both are served by one OpenAI-compatible endpoint.

    curate.py <source folder> --base-url <…/v1> --curator-model <id> --checker-model <id>
              [--api-key-env VAR | --api-key-name NAME] [--slots 9] [--raster-wait 900] [--no-raster]

Stages (all model calls share one cached prefix: rules + schema card + the paper as numbered sentences):
 0  code: document map (doc_map.py) and vector panels (vec_fig.py), in parallel with stage 1
 1  curator skeleton: the shared record registry (ids, labels, owning section) + the figure plan
 2  in parallel: curator section calls (Python against api.py), vector-figure calls (rows from vec_fig data),
    raster figure jobs written for a page-image reader (cropped PNGs + prompt -> work/rows/<job>.rows)
 3  code: build (one Doc, statement by statement), d.save() = full source check
 4  fix calls on the error lines only (line-range edits), checker value check, rebuild
 5  code: figure rows -> fragments -> merge; scale source check; postcheck
Usage of every call is logged to work/engine/usage.jsonl; a summary goes to work/engine/summary.json.
"""
import argparse
import ast
import contextlib
import io
import json
import os
import re
import shlex
import subprocess
import tempfile
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import llm  # noqa: E402
import textidx  # noqa: E402
import vecpanels
import fixgraph  # noqa: E402
import dsl  # noqa: E402
import card  # noqa: E402

import env  # noqa: E402

PY = env.PY
SECTIONS = ["prep", "char", "echem", "results", "comp", "comptab", "claims"]
KIND_LABEL = {"species": "ChemicalSpecies", "material": "Material", "catalyst": "Catalyst", "sample": "CatalystSample",
              "prep": "Preparation", "state": "CatalystState", "char": "Characterization", "electrolyte": "Electrolyte",
              "electrode": "Electrode", "cell": "ElectrochemicalCell", "test": "CatalyticTest", "ts": "TimeSeries",
              "reaction": "Reaction", "comp": "Computation", "model": "Model", "smodel": "StructureModel",
              "var": "Variable", "claim": "Claim", "hyp": "Hypothesis", "dataset": "Dataset", "analysis": "Analysis",
              "refel": "ReferenceElectrode", "method": "Method", "software": "Software", "instrument": "Instrument"}
SCOPE = {
    "prep": "HEADER (title, description: full reference from page 1 and what was not examined: micrographs, spectra "
            "shapes). Every ChemicalSpecies (reactants, products, reagents, solvents, isotopologues), Material, "
            "Catalyst (HAS_COMPONENT with role) and CatalystSample (HAS_FORMULATION) of the paper; every Preparation "
            "with its ProcedureSteps (amounts, temperatures, times, atmospheres as values), HAS_INPUT links with "
            "synthesis_function, PREPARED_BY links; the electrode preparation (catalyst ink, loading) too.",
    "char": "Every Characterization (XRD, TEM, HRTEM, STEM-EDX, XPS, XAFS/EXAFS, ICP, UV-vis, NMR, IC, SEIRAS, EIS, "
            "capacitance...) with CHARACTERIZES (sample) and USES_INSTRUMENT (Instrument records you create, model "
            "and maker as printed), results stated in text or tables as result_values (each with a Variable you "
            "create, quantity_kind); CatalystStates (as-prepared structure, phase, morphology, size; post-test "
            "states) with STATE_OF, REACHED_BY, DETERMINED_BY; fits as Analysis. Tables of characterization results "
            "(EXAFS fits, ICP time series) cell by cell with C().",
    "echem": "The electrochemical setup (ElectrochemicalCell, Electrode records with roles, ReferenceElectrode, "
             "Electrolyte records with their composition: one L(electrolyte, 'HAS_COMPONENT', species, "
             "concentration=V(<c>, 'M', sid)) per printed component (1 M KOH + 1 M KNO3 = two links; 0.1 M KOH for "
             "SEIRAS is its own Electrolyte), the result Variables of the registry with quantity_kind and unit) and "
             "every CatalyticTest of the registry with all its conditions (potential: cite the sentence or caption "
             "that prints each number; duration, control_mode, current_normalization, ir_compensation, temperature "
             "only if printed), links USES_CATALYST/IN_ELECTROLYTE/USES_ELECTRODE/IN_CELL/OF_REACTION/PART_OF/"
             "CONTROL_FOR/HAS_OUTPUT, TimeSeries records. NO result values (section `results` adds them).",
    "results": "The results printed in TEXT or tables for the registry's CatalyticTests (FE per product, NH3 yield "
               "rates, partial/total current densities, onset potentials, stability numbers, capacitances, Rct, and the "
               "best/maximum values the text states for each catalyst series), added "
               "with ADD(test_id, list_property, V(...)) or SET(test_id, property, V(...)) on the tests the echem "
               "section creates (registry ids), using the registry's Variables for result_values; the product "
               "quantification (UV-vis/Nessler, IC, NMR) as a Characterization each of the electrolyte after the test "
               "with its calibration numbers; second-hand comparison tables (cited works) only as Claims or with "
               "evidence noting the cited work. You create no CatalyticTest, except in a REVIEW (a paper with no "
               "runs of its own), whose comparison tables are its data: there each table row is a CatalyticTest "
               "`test/cited-<table>-r<row>` (N, evidence R(table, row)) with its electrode/electrolyte as printed "
               "and its values from C(), note=\"second-hand: the work cited as ref. [n]\".",
    "comp": "Every Computation (DFT, GC-DFT, ML) with level_of_theory, charge_treatment, settings (a map of values: "
            "cutoffs, k-points, smearing, convergence), USES_METHOD (functional, vdW, solvation: Method records), "
            "USES_SOFTWARE (VASP, QE, ...: Software records), USES_MODEL (StructureModel: slabs, facets), Reactions "
            "(HAS_PARTICIPANT to species) that energies target, computed energies printed in TEXT as values of their "
            "kind; the machine-learned model (Model: kind, inputs, training data, validation numbers); Datasets. "
            "Table numbers are NOT yours (section `comptab`).",
    "comptab": "The computational TABLES only (energy corrections, adsorption/formation energies, numbers of "
               "systems, bond lengths: every numeric cell) as values with C(table, row, column, unit, id=..., "
               "target=/unresolved_target=, variable=...) added with ADD/SET to the registry's Computation records "
               "(or a Dataset/Computation you create as `comp/comptab-<slug>` when no registry record fits), each "
               "value's id snake_case and unique. Every row and every column of the table: rows of measured performance "
               "(voltage, FE, current density, flow, efficiency, stability) as well as computed rows, and the columns of "
               "cited works (note=\"second-hand: ref. [n]\") as well as this work's. Use loops over rows and columns.",
    "claims": "Claims (each a distinct conclusion of the paper in your own words, `statement`, CONCLUDES from the "
              "experiment or computation that supports it, ABOUT its subject) and Hypotheses; 5-8 claims, each statement one "
              "sentence of at most 25 words with no numbers (values belong on records); write them as a loop over a list "
              "of tuples (id, statement, kind, [supporting record ids], about, [evidence sentence ids]): record ids go to "
              "CONCLUDES links only, evidence is always sentence ids like \"5.4\", never a record id. "
              "Also GAP() for things the paper leaves unstated that matter (e.g. no electrolyte temperature).",
}

# the same scopes for section lines (dsl.py) instead of Python
SCOPE_DSL = dict(SCOPE)
SCOPE_DSL["echem"] = SCOPE["echem"].replace(
    "one L(electrolyte, 'HAS_COMPONENT', species, concentration=V(<c>, 'M', sid)) per printed component",
    "one `L HAS_COMPONENT <electrolyte> <species> @<sid> | concentration=<c> M` per printed component")
SCOPE_DSL["results"] = SCOPE["results"].replace(
    "added with ADD(test_id, list_property, V(...)) or SET(test_id, property, V(...)) on the tests the echem section creates",
    "added as `USE <test id>` then `.<list property>[<value id>] = <value> @<sid> | target=...` lines on the tests the echem "
    "section creates").replace("(N, evidence R(table, row))", "(a record line with evidence @<table>:<row>)").replace(
    "its values from C()", "its values as table cells (`tab1:3:2 %`)")
SCOPE_DSL["char"] = SCOPE["char"].replace("cell by cell with C().", "cell by cell as table cells (`tab1:3:2 nm`).")
# sections written as Python even in the line format: a table of many rows x columns is one loop in Python but one line
# per cell in section lines, and a model asked for one line per cell writes some rows and drops the rest
PY_SECTIONS = {"comptab"}
SCOPE_DSL["comptab"] = ("The computational TABLES only (energy corrections, adsorption/formation energies, numbers of "
                        "systems, bond lengths: every numeric cell) as table-cell values (`.<list property>[<value id>] = "
                        "tab1:<row>:<col> eV | target=... or unresolved_target=\"...\"; variable=...`) on the registry's "
                        "Computation records (or a Dataset/Computation you create as `comp/comptab-<slug>` when no registry "
                        "record fits), each value id snake_case and unique. Brace expansion does not cover table cells: one "
                        "line per cell.")
SCOPE_DSL["claims"] = ("Claims (each a distinct conclusion of the paper in your own words, CONCLUDES from the experiment or "
                       "computation that supports it, ABOUT its subject) and Hypotheses; 5-8 claims. Per claim three kinds of "
                       "line and nothing else: `claim/<slug> Claim @<sentence ids> | statement=\"<one sentence, at most 25 "
                       "words, no numbers>\"; claim_kind=<enum>; claim_status=supported`, then `< CONCLUDES <supporting record "
                       "id> @<sid>` (one per supporting record) and `> ABOUT <subject record id> @<sid>`. Evidence is only "
                       "sentence ids. Also GAP lines for things the paper leaves unstated that matter (e.g. no electrolyte "
                       "temperature).")


def now():
    return time.time()


class Run:
    def __init__(self, folder: Path, a):
        self.f = folder
        self.a = a
        self.w = folder / "work"
        self.g = self.w / "engine"
        self.g.mkdir(parents=True, exist_ok=True)
        llm.LEDGER = str(self.g / "usage.jsonl")
        self.t0 = now()
        self.times = {}
        self.text_file = next((self.w / "texts").glob("*.txt"))
        self.ix = textidx.Index(self.text_file)
        brief = (folder / "BRIEF.md").read_text()
        self.prefix = re.search(r"Ids start `([^`]+)`", brief).group(1)
        self.fmt = getattr(a, "format", "python")
        self.dsl = set()                              # section keys whose saved text is section lines (dsl.py)
        self.dsl_problems = {}                        # section -> lines the compiler could not read
        self._compile_lock = threading.Lock()
        rules = "rules_dsl.md" if self.fmt == "dsl" else "rules.md"
        self.system = (HERE / rules).read_text() + "\n" + card.text(self.g)
        self.log_lines = []
        # a page that is a data listing (tens of thousands of numbers, e.g. a raw spectrum or a measurement log printed
        # in the SI) would fill every call's context: it is left out of the prompt, named, and its numbers are not
        # curated from the page text (a data file is curated as a data file)
        self.finish = {}
        self.dump_pages = [p for p in self.ix.order if data_listing(" ".join(self.ix.pages[p]))]
        self.paper = "PAPER (numbered sentences)\n" + self.ix.render(skip_pages=self.dump_pages) + "".join(
            f"\n[p {p}] (a data listing of {len(' '.join(self.ix.pages[p])) // 1000}k characters, left out)"
            for p in self.dump_pages)

    # ------------------------------------------------------------------ helpers
    def log(self, msg):
        line = f"[{now() - self.t0:6.1f}s] {msg}"
        print(line, flush=True)
        self.log_lines.append(line)

    def ask(self, task: str, label: str, model=None, max_tokens=24000, effort=None):
        if model is None and label.startswith("sec_") and getattr(self.a, "section_model", "curator") == "checker":
            model = llm.CHECKER                       # section code from the checker (no reasoning tokens)
        model = model or llm.CURATOR                  # read at call time: configure() sets it after import
        if effort is None:
            effort = self.a.code_effort if label.startswith(("sec_", "vec_", "fix")) else self.a.effort
        msgs = [{"role": "system", "content": self.system},
                {"role": "user", "content": self.paper + "\n\n" + task}]
        text, row = llm.call(model, msgs, label=label, max_tokens=max_tokens, effort=effort,
                              draft_guard=model == llm.CURATOR)
        (self.g / f"{label}.out").write_text(text)
        self.finish[label] = row["finish"]
        self.log(f"{label}: {row['prompt_tokens']} in ({row['cached_tokens']} cached), {row['completion_tokens']} out "
                 f"({row['reasoning_tokens']} reasoning), {row['seconds']} s, {row['finish']}")
        return text

    # ------------------------------------------------------------------ stage 0
    def doc_map(self):
        if not (self.w / "doc_map.json").exists():
            subprocess.run([PY, str(HERE / "doc_map.py"), str(self.f)], capture_output=True, text=True)
        self.dm = json.loads((self.w / "doc_map.json").read_text())
        self.pdfs = {"article": next((self.f / "pdfs").glob("*.pdf")).as_posix(),
                     "si": [p for p in self.dm["pdfs"] if "_SI" in p][0] if len(self.dm["pdfs"]) > 1 else None}
        self.vec = {f"{r['fig']}{r['panel']}": r for r in vecpanels.extract(self.dm, self.pdfs, self.g / "vec")}
        self.log(f"doc map + vector panels: {sum(map(vecpanels.extractable, self.vec.values()))}/{len(self.vec)} "
                 "panels extractable")

    def captions(self) -> str:
        out = []
        for sid, s in self.ix.sent.items():
            m = re.search(r"((?:Supplementary )?(?:Figure|FIGURE|Fig\.) S?\d+ ?[|.] ?[A-Z(][^.]{5,120}\.)", s)
            if m and (m.start() < 80):
                out.append(f"{sid}: {m.group(1)}")
        return "\n".join(out)

    def tables_text(self) -> str:
        from cur import subscript_row
        out = []
        for t in self.dm.get("tables", []):
            out.append(f"## {t['id']} (p. {t['page']})")
            for i, r in enumerate(t["rows"]):
                out.append(f"row {i}: " + " | ".join(c.replace("\n", " ") for c in subscript_row(r["cells"])))
        return "\n".join(out)

    def figures_text(self) -> str:
        return "\n".join(f"- {f['id']} p. {f['page']} [{f['kind']}] {f['caption'][:110]}" for f in self.dm["figures"])

    # ------------------------------------------------------------------ stage 1
    def skeleton(self):
        task = f"""FIGURE CAPTIONS FOUND (sentence id: caption start)
{self.captions()}

TASK: SKELETON. Plan the graph before section writers fill it in parallel. Sections that own records: prep (species,
materials, catalysts, samples, preparations), char (characterizations, catalyst states), echem (electrochemical
setup, every catalytic test and control, time series, result variables), comp (computations, reactions, models,
methods), claims (claims, hypotheses). Output ONLY lines of two kinds, nothing else:

REC <id> <Label> <section> | <short name>         e.g. `REC species/{{nh3,no3}} ChemicalSpecies prep | ammonia, nitrate`
  every record that another section or a figure value will refer to: all ChemicalSpecies, Materials, Catalysts,
  CatalystSamples, CatalystStates, Preparations, Characterizations, every CatalyticTest (one per catalyst and
  potential, controls, stability, LSV; only potentials or currents the text names or a caption lists: "tested from
  -0.4 to -1.2 V" is not a list of runs, so never fill in steps it does not print; the figure stage adds runs a
  figure plots), TimeSeries, Electrolytes, Electrodes, the cell, Computations, Reactions,
  Models, StructureModels, and every Variable a figure value or a result will use (REC var/j-geo Variable echem |
  current density, geometric area).
  Records only one section uses (procedure steps, instruments, methods, software) are NOT listed.
  Ids: <kind>/<slug>, lower-case, e.g. test/ca-cupd-m0p5, sample/cupd-nc, species/nh3. Brace expansion saves output:
  `REC test/ca-{{cupd,cu,pd}}-m0p{{2,3,4,5,6}} CatalyticTest echem | NO3RR CA 1 h` makes 15 records.
FIG <figure id> <panels> | <what the panels plot and exactly which registry records get which values (property,
  target species, variable), and for a trace vs time the reading step>
  one line per figure, article AND Supplementary, with any panel that shows numbers: plotted data (LSV/CA curves,
  bars, points, stability traces, free-energy profiles, scaling/parity/volcano plots, model decompositions,
  posterior distributions with inset tables), printed numbers (bar labels, inset tables, fit values, MAE), and the
  positions of labelled peaks in XRD patterns (2θ) and XPS spectra (binding energy). Leave out only micrographs,
  schematics and structure pictures. Reading steps: a 1 h CA trace every 10 min, a 12 h test every 1 h, LSV/HER
  curves at every 0.1 V. Every record a figure value needs must be a REC line. Figure ids as fig5 / figS28.
  Example: FIG fig5 c | FE of NH3 vs potential, bars per catalyst -> faradaic_efficiency target=species/nh3 on
  test/ca-{{cupd,cu,pd}}-m0p{{2,3,4,5,6}}
Write the REC lines first, then the FIG lines."""
        out = self.ask(task, "skeleton", max_tokens=16000)
        self.registry, self.figplan = [], []
        for ln in out.splitlines():
            ln = ln.strip().strip("`")
            m = re.match(r"^REC\s+(\S+)\s+(\w+)(?:\s+(\w+))?\s*(?:\|\s*(.*))?$", ln)
            if m:
                a, b = m.group(2), m.group(3)
                if b is None or a in SECTIONS:          # label left out: infer it from the id's kind
                    sec, lab = (a if a in SECTIONS else (b or "echem")), None
                else:
                    sec, lab = b, a
                for rid in expand(m.group(1)):
                    self.registry.append((rid, lab or KIND_LABEL.get(rid.split("/")[0], "Variable"), sec,
                                          (m.group(4) or "").strip()))
                continue
            m = re.match(r"^FIG\s+(\S+)\s*([a-z,\- ]*)\|\s*(.*)$", ln)
            if m:
                pls = re.sub(r"[^a-z]", "", m.group(2))
                more = "".join(re.findall(r";\s*([a-z]{1,4})\s*\|", m.group(3)))
                if pls and more:      # "fig4 a | Pd 3d ...; b | Cu 2p ..." plans panels a and b
                    pls = "".join(sorted(set(pls + re.sub(r"[^a-z]", "", more))))
                self.figplan.append({"fig": m.group(1), "panels": pls, "action": m.group(3)})
        known = {r[0] for r in self.registry}
        for p in self.figplan:                         # variables the plan uses but nobody registered
            for v in re.findall(r"\bvar/[a-z0-9_-]+", p["action"]):
                if v not in known:
                    known.add(v)
                    sec = "comp" if re.search(r"\b(comp|model|smodel)/", p["action"]) else (
                        "char" if "char/" in p["action"] else "echem")
                    self.registry.append((v, "Variable", sec, "used by figure values"))
        seen, reg = set(), []
        for r in self.registry:
            if r[0] not in seen:
                seen.add(r[0])
                reg.append(r)
        self.registry = reg
        (self.g / "registry.json").write_text(json.dumps({"registry": self.registry, "figplan": self.figplan}, indent=1))
        self.log(f"skeleton: {len(self.registry)} records, {len(self.figplan)} figure jobs")

    def plan_vector_panels(self):
        """Vector panels the figure plan left out are added: their numbers are extracted by code, cheap to transcribe."""
        covered = {(p["fig"], pl) for p in self.figplan for pl in (p["panels"] or "*")}
        added = []
        for key, v in sorted(self.vec.items()):
            # every drawn plot panel (vector-extractable or not; not embedded photos) the plan left out
            plot = v.get("ok") is not None and "embedded image" not in v.get("why", "")
            if plot and (v["fig"], v["panel"] or "*") not in covered and (v["fig"], "*") not in covered:
                self.figplan.append({"fig": v["fig"], "panels": v["panel"], "action": "every plotted series and "
                                     "printed number of this panel: values on the registry records they belong to "
                                     "(added by code: the plan left this plot panel out)"})
                added.append(key)
        if added:
            self.log(f"figure plan: vector panels added by code: {added}")
        # every figure the plan left out entirely: the skeleton's plan varies between runs (one may drop SI
        # figures another kept); the raster reader records what is plotted or printed, or a gap for a micrograph
        planned = {p["fig"] for p in self.figplan}
        missing = [f["id"] for f in self.dm["figures"] if f["id"] not in planned]
        for fid in missing:
            self.figplan.append({"fig": fid, "panels": "", "action": "every plotted series, labelled peak and printed "
                                 "number of this figure on the registry records it belongs to (added by code: the "
                                 "plan left this figure out); a micrograph without numbers: one gap row"})
        if missing:
            self.log(f"figure plan: figures added by code: {missing}")

    def registry_text(self, mark=None) -> str:
        return "\n".join(f"{r[0]} {r[1]} {r[2]}" + (f" | {r[3]}" if r[3] else "") for r in self.registry)

    def figplan_text(self) -> str:
        return "\n".join(f"{p['fig']} {p['panels']} | {p['action']}" for p in self.figplan)

    # ------------------------------------------------------------------ stage 2: sections
    def results_parts(self):
        """The registry's CatalyticTests split in two halves when there are many (each half its own results call, so the
        longest section call is about half as long); [] when one call is enough."""
        tests = [r[0] for r in self.registry if r[1] == "CatalyticTest"]
        if len(tests) < self.a.split_results:
            return []
        h = (len(tests) + 1) // 2
        return [tests[:h], tests[h:]]

    def section(self, sec: str, part=None):
        own = [r[0] for r in self.registry if r[2] == sec]
        if sec in ("comp", "comptab") and not [r for r in self.registry if r[2] == "comp"] \
                or sec == "comptab" and not self.dm.get("tables"):
            # nothing to write: no computation in the plan (comp, comptab) or no table (comptab)
            self.log(f"sec_{sec}: skipped (no {'table' if self.registry and sec == 'comptab' and [r for r in self.registry if r[2] == 'comp'] else 'computation'} in the plan)")
            return ""
        label, only = sec, ""
        if part is not None:                          # results split by tests: (index, tests of this call)
            k, tests = part
            label = sec if k == 0 else f"{sec}{k + 1}"
            only = (f"\nTHIS CALL covers the results of these CatalyticTests only (a parallel call does the others): "
                    f"{', '.join(tests)}.")
            if k > 0:
                only += (" The product quantification Characterizations and second-hand comparison tables are done by the "
                         "other call; create no records except Variables only you use (ids `var/" + label + "-<slug>`).")
                own = []
        lines = self.fmt == "dsl" and sec not in PY_SECTIONS
        cells = "`tab1:<row>:<column> <unit>`" if lines else "C(table_id, row, column, unit)"
        task = f"""TABLES (cell grids; use {cells} for their numbers)
{self.tables_text()}

REGISTRY (id Label section | name): the shared records. Each section creates its own; refer to the others by id.
{self.registry_text()}

FIGURE PLAN (a later stage adds these figure values; you create the records with their conditions, not the values)
{self.figplan_text()}

{self.section_task(sec, own, only)}"""
        code = self.ask(task, f"sec_{label}", max_tokens=24000)
        code = strip_fences(code)
        if lines:
            self.dsl.add(label)
        self.save_sec(label, code)
        return code

    def section_task(self, sec, own, only):
        if self.fmt != "dsl" or sec in PY_SECTIONS:
            api = ""
            if self.fmt == "dsl":                     # the system prompt documents section lines: give the Python API
                r = (HERE / "rules.md").read_text()
                i = r.find("## The build API")
                api = r[i:r.find("\n## ", i + 5)].strip() + "\n\n"
            return api + f"""TASK: SECTION `{sec}`. Write the Python build code for this section only (not section lines).
Scope: {SCOPE[sec]}{only}
You create (N) exactly these registry records: {', '.join(own) if own else '(none)'}; plus records only you use
(procedure steps, instruments, methods, software, variables) with ids `<kind>/{sec}-<slug>` (e.g. `instrument/{sec}-tem`).
Link to other sections' records by their registry ids; never create them. Record everything this scope covers that
the text and tables print, with values and evidence. Output only the Python code (no fences, no prose)."""
        return f"""TASK: SECTION `{sec}`. Write the section lines for this section only.
Scope: {SCOPE_DSL[sec]}{only}
You create (record lines) exactly these registry records: {', '.join(own) if own else '(none)'}; plus records only you
use (procedure steps, instruments, methods, software, variables) with ids `<kind>/{sec}-<slug>` (e.g.
`instrument/{sec}-tem`). Values and links on other sections' records go after `USE <registry id>`; never create those
records. Record everything this scope covers that the text and tables print, each value with its `@` evidence (sentence
ids only). Write what many records share once (DEFAULT <Label>, USE <ids or pattern*>, brace expansion), not per record.
Output only the lines (no fences, no prose, no Python)."""

    def save_sec(self, label, text):
        """A section's text: section lines in sec_<label>.dsl (with the Python they compile to in sec_<label>.py), else
        Python in sec_<label>.py."""
        if label in self.dsl:
            (self.g / f"sec_{label}.dsl").write_text(text)
            (self.g / f"sec_{label}.py").write_text(self.compile(label, text)[0])
        else:
            (self.g / f"sec_{label}.py").write_text(text)

    def compile(self, label, text):
        with self._compile_lock:                     # sections compile in parallel threads: fill the caches once
            if getattr(self, "_lists", None) is None:
                self._fill_compile_caches()
        return dsl.to_code(text, self._lists, values=self._values, known=[r[0] for r in getattr(self, "registry", [])],
                           plain=self._plain, plain_lists=self._plain_lists)

    def _fill_compile_caches(self):
        lists = self.list_props()
        from cur import Doc
        try:
            spec = self.d.spec
        except AttributeError:
            spec = Doc(str(self.f)).spec
        self._values = {k for n in list(spec["nodes"].values()) + [spec["common"]["node"]]
                        for k, v in (n.get("properties") or {}).items() if isinstance(v, dict) and v.get("type") == "value"}
        self._plain = {k for n in list(spec["nodes"].values()) + [spec["common"]["node"]]
                       for k, v in (n.get("properties") or {}).items() if isinstance(v, dict) and v.get("type") in
                       ("text", "string", "enum", "date", "datetime", "integer", "number", "boolean")}
        vlists = {k for n in list(spec["nodes"].values()) + [spec["common"]["node"]]
                  for k, v in (n.get("properties") or {}).items() if isinstance(v, dict) and v.get("type") == "list"
                  and (v.get("items") or {}).get("type") == "value"}
        self._plain_lists = {k for n in list(spec["nodes"].values()) + [spec["common"]["node"]]
                             for k, v in (n.get("properties") or {}).items() if isinstance(v, dict)
                             and v.get("type") == "list" and (v.get("items") or {}).get("type") in ("text", "enum", "string")}
        self._plain_lists -= vlists
        self._lists = lists                       # last: its presence means every cache is filled

    # ------------------------------------------------------------------ stage 2: vector figures
    def vector_rows(self):
        figs = sorted({v["fig"] for v in self.vec.values() if vecpanels.extractable(v)
                       and any(p["fig"] == v["fig"] for p in self.figplan)})
        with ThreadPoolExecutor(4) as ex:
            return list(ex.map(self.vector_fig, figs))

    def vector_fig(self, fig):
        try:
            return self._vector_fig(fig)
        except Exception as e:  # noqa: BLE001
            self.log(f"vec_{fig}: failed ({e})")
            return ""

    def _vector_fig(self, fig):
        panels = [v for v in self.vec.values() if v["fig"] == fig and vecpanels.extractable(v)]
        summ = "\n".join(vecpanels.summarize(v) + self.panel_text(v) for v in panels)
        task = f"""REGISTRY (id Label section | name)
{self.registry_text()}

FIGURE PLAN (this call: {fig})
{chr(10).join(f"{p['fig']} {p['panels']} | {p['action']}" for p in self.figplan if p['fig'] == fig)}

VECTOR PANEL DATA (exact, extracted by code from the PDF drawing; numbers in axis units; colours with legend labels
where found; black vsegs/hsegs are usually error bars and their caps; hsegs of a colour are bar tops; a curve's
"y at x" gives its value at those x)
{summ}

TASK: VECTOR FIGURE ROWS. Write value rows for EVERY one of these panels: {", ".join(f"{v['fig']}{v['panel']}" for v in panels)}
(each gets its `panel` line and rows; a panel with no plan line still gets rows for its plotted series). Format (one
statement per line; values with spaces in "quotes"):
panel <fig id><panel letter>                      e.g. `panel fig5c` (code adds locator, region, caption quote, axes)
defaults prop=<list property> unit=<unit> target=<species id> var=<variable id> id=<value id template> def=<definition template> errorbar=sd:<n> or errorbar=
<record id> <value> <uncertainty> [x=<abscissa>] [key=value ...]
- prop: faradaic_efficiency | partial_current_density | result_values (result_values needs var=); `defaults` lines
  accumulate within a panel. id/def may use {{x}} (e.g. id=j_{{x}} def="at {{x}} V vs RHE").
- value: copy the number exactly as the data gives it (do not round). Uncertainty: with errorbar=sd:<n> (caption says SD
  of n measurements) half the error bar length (black vseg yhi-ylo over 2, or cap-to-cap/2); else the drawing
  resolution: 0.2 % of the y axis span.
- curves (LSV, CA, traces): do NOT copy their values; write one statement per curve and code writes a row at every
  sampled x of its "y at x" list with the exact numbers:
  curve <colour> [piece=<n>] rec=<record id> prop=.. var=.. unit=.. id=<template> def=<template>
  (piece=<n> picks "curve <n>" when one colour has several curves; without it all of that colour's curves; a curve
  of one record per piece, e.g. two catalysts in one colour, needs piece=). Templates use {{x}}.
- markers and square markers (scatter, parity, volcano points): do NOT copy them; write one statement per symbol set
  and code writes a row per symbol with the exact numbers:
  series <colour> <markers|squares> rec=<record id> prop=.. var=<y variable> unit=.. id=<template> def=<template> [xvar=<x variable> xunit=.. xid=<template> xdef=<template>]
  Templates may use {{label}} (the printed point label code matched to the symbol, e.g. Ag, Cu(100)), {{x}}, {{i}}.
  var= is the y-axis quantity and xvar= the x-axis quantity: read both axis titles in the panel's printed text; they
  decide over the plan's variable names (a colour bar's quantity is neither). A parity plot's x is the reference
  method's value of the same quantity (a var of its own, e.g. the DFT value).
  Give xvar= when the x axis is itself a result (one computed or measured quantity against another: scaling
  relations, parity plots, model-vs-model energies): code then also writes each symbol's x value under xvar.
  Circles and squares of one colour are different series (e.g. two facets): one statement each.
- bars (hsegs or rects): one row per bar.
- printed numbers in a panel's text that are results (MAE, R², fit values, labelled energies): one row each, value as
  printed (prop=result_values with a fitting var=).
- record ids exactly from the registry (the record the panel's plan line names, else the closest Computation,
  Characterization or test). Output only the rows.
variable var/<slug> <quantity_kind> unit=<unit> | <name>   only when no registry Variable fits (e.g. a plotted
  free energy, peak position or resistance with no var/ in the registry): declare it once, then use var=var/<slug>.
"""
        out = strip_fences(self.ask(task, f"vec_{fig}", max_tokens=9000, model=llm.CHECKER))
        (self.w / "rows").mkdir(exist_ok=True)
        (self.w / "rows" / f"vec-{fig}.rows").write_text(out)
        return out

    # ------------------------------------------------------------------ stage 2: raster jobs
    def raster_jobs(self):
        import pymupdf
        jobs = []
        rdir = self.g / "raster"
        rdir.mkdir(exist_ok=True)
        figs = {f["id"]: f for f in self.dm["figures"]}
        for p in self.figplan:
            f = figs.get(p["fig"])
            if not f:
                continue
            regs = vecpanels.panel_regions(f)
            want = [(pl, reg) for pl, reg in regs if (not p["panels"] or not pl or pl in p["panels"])]
            todo = [(pl, reg) for pl, reg in want if not vecpanels.extractable(self.vec.get(f"{f['id']}{pl}", {}))]
            if not todo:
                continue
            fpage = f.get("figure_page", f["page"])     # the figure may end the page before its caption
            si = str(fpage).startswith("S")
            pdf = self.pdfs["si" if si else "article"]
            page = int(str(fpage).lstrip("S"))
            doc = pymupdf.open(pdf)
            pg = doc[page - 1]
            W, H = pg.rect.width, pg.rect.height
            imgs = []
            for pl, reg in todo:
                png = rdir / f"{f['id']}{pl}.png"
                # a margin so tick labels and axis titles outside the drawn region stay in the crop
                x0, y0, x1, y1 = max(0, reg[0] - 0.08), max(0, reg[1] - 0.01), min(1, reg[2] + 0.02), min(1, reg[3] + 0.035)
                pg.get_pixmap(clip=pymupdf.Rect(x0 * W, y0 * H, x1 * W, y1 * H), dpi=220).save(png)
                imgs.append({"panel": f"{f['id']}{pl}", "png": str(png), "region": reg})
            prev = next((j for j in jobs if j["fig"] == f["id"]), None)
            if prev:          # one job (one rows file) per figure: a second plan line for it adds its panels
                have = {i["panel"] for i in prev["images"]}
                prev["images"] += [i for i in imgs if i["panel"] not in have]
                if p["action"] not in prev["action"]:
                    prev["action"] += f"; {p['panels'] or 'all'} | {p['action']}"
                continue
            jobs.append({"job": f["id"], "fig": f["id"], "page": f["page"], "action": p["action"], "images": imgs})
        self.raster = jobs
        (self.g / "raster_jobs.json").write_text(json.dumps(jobs, indent=1))
        self.log(f"raster jobs: {len(jobs)} figures, {sum(len(j['images']) for j in jobs)} panel images")

    @staticmethod
    def unique_value_ids(g: dict, frags: list) -> int:
        """Two panels that plot the same quantity on the same record (Fig. 5c and Supplementary Fig. 37c) write the
        same value id; merge.py would fold them into one value anchored on one panel. A colliding id gets the
        panel of its evidence as a suffix, so each panel's reading stays its own value (also for repeats in a job)."""
        seen = set()
        for n in g["nodes"] + g["links"]:
            for k, v in (n.get("props") or {}).items():
                if isinstance(v, list):
                    seen |= {(n["id"], k, x.get("id")) for x in v if isinstance(x, dict) and x.get("id")}
        renamed = 0
        for fp in frags:
            fr = json.loads(fp.read_text())
            for p in fr.get("patches") or []:
                loc = {e.get("id"): e.get("locator", "") for e in p.get("evidence") or []}
                for prop, vals in (p.get("append") or {}).items():
                    for x in vals if isinstance(vals, list) else []:
                        if not isinstance(x, dict) or not x.get("id"):
                            continue
                        key = (p["node"], prop, x["id"])
                        if key in seen:
                            l = loc.get((x.get("evidence_ids") or [""])[0], "")
                            m = re.search(r"(Supplementary )?Fig\. (\d+)([a-z]?)", l)
                            suf = (("figs" if m.group(1) else "fig") + m.group(2) + m.group(3)) if m else fp.stem
                            new, i = f"{x['id']}_{suf}".replace("-", "_"), 2
                            while (p["node"], prop, new) in seen:
                                new, i = f"{x['id']}_{suf}_{i}".replace("-", "_"), i + 1
                            x["id"] = new
                            renamed += 1
                        seen.add((p["node"], prop, x["id"]))
            fp.write_text(json.dumps(fr, ensure_ascii=False))
        return renamed

    def panel_text(self, v) -> str:
        """The words printed inside a vector panel's region (axis labels, insets such as 'MAE = 0.13 eV')."""
        try:
            import pymupdf
            doc = pymupdf.open(self.pdfs["si" if str(v["fig"]).startswith("figS") else "article"])
            pg = doc[int(v["pdf_page"]) - 1]
            W, H, r = pg.rect.width, pg.rect.height, v["region"]
            txt = " ".join(pg.get_text(clip=pymupdf.Rect(r[0] * W, r[1] * H, r[2] * W, r[3] * H)).split())
            return f"\n printed text: {txt[:400]}" if txt else ""
        except Exception:  # noqa: BLE001
            return ""

    def printed_numbers(self, figs) -> dict:
        """Numbers printed as text inside each figure's region (labels such as MAE = 0.13 eV), by figure id."""
        import pymupdf
        out = {}
        for fid, f in figs.items():
            try:
                si = str(f["page"]).startswith("S")
                doc = pymupdf.open(self.pdfs["si" if si else "article"])
                pg = doc[int(str(f["page"]).lstrip("S")) - 1]
                W, H = pg.rect.width, pg.rect.height
                r = f.get("region") or [0, 0, 1, 1]
                txt = pg.get_text(clip=pymupdf.Rect(r[0] * W, r[1] * H, r[2] * W, r[3] * H))
                out[fid] = {float(x.replace("−", "-")) for x in re.findall(r"[−-]?\d+(?:\.\d+)?", txt)}
            except Exception:  # noqa: BLE001
                out[fid] = set()
        return out

    def raster_prompt(self, job, read: int = 1) -> str:
        cap = [f"{sid} {s}" for sid, s in self.ix.sent.items() if self.ix.page_of(sid) == str(job["page"])]
        name = job["job"] if read == 1 else f"{job['job']}.r{read}"
        return RASTER_PROMPT.format(job=job["job"], action=job["action"], images="\n".join(
            f"- {i['panel']}: {i['png']}" for i in job["images"]), page_text="\n".join(cap)[:6000],
            registry=self.registry_text(), folder=self.f, rows=self.w / "rows" / f"{name}.rows")

    def measure_traces(self):
        """Eye-read trace values (jobs whose plan names CA/LSV/curves) replaced by the value measured on the drawn
        curve (rastertrace.py): frames and tick labels give the axes, the worker's reading names the curve. The
        eye-read rows are kept as <job>.rows.eye."""
        import rastertrace
        rd, rep = self.w / "rows", {}
        jobs = [j for j in (self.raster or []) if TRACE.search(j["action"]) and len(j["images"]) == 1
                and (rd / f"{j['job']}.rows").exists()]
        if jobs and not rastertrace.TESS:             # no tesseract: axes cannot be calibrated, the eye values stay
            self.log(f"traces not measured (no tesseract; set SCALE_TESSERACT): {[j['job'] for j in jobs]}")
            return {j["job"]: {"skip": "no tesseract"} for j in jobs}

        def one(j):
            f = rd / f"{j['job']}.rows"
            eye = rd / f"{j['job']}.rows.eye"
            if not eye.exists():
                eye.write_text(f.read_text())
            try:
                text, r = rastertrace.snap_rows(eye.read_text(), j["images"][0]["png"], None)
            except Exception as e:  # noqa: BLE001
                return j["job"], {"error": str(e)[:200]}
            # an eye-read trace on a panel whose axes do not calibrate cannot be checked against the drawn curve, and
            # a shared offset of the reading (a mis-read axis) is invisible to any second read: its series are left
            # out with UNCAL_TRACES=drop (off by default: it removes more correct readings than wrong ones), bars and single points stay
            bad = {p for p, st in (r.get("panels") or {}).items()
                   if re.search(r"no calibration|implausible|outside frame", str(st))}
            if r.get("skip") and not r.get("panels"):
                bad = {"*"}
            dropped = 0
            if bad and os.environ.get("UNCAL_TRACES", "keep") == "drop":
                import consensus
                text, dropped = consensus.drop_series(text, bad)
            f.write_text(text)
            return j["job"], {k: v for k, v in r.items() if k != "panels"} | {"panels": r.get("panels"),
                                                                              "uncalibrated_dropped": dropped}
        with ThreadPoolExecutor(8) as ex:
            rep = dict(ex.map(one, jobs))
        if rep:
            self.log(f"traces measured: {json.dumps(rep)}")
        return rep

    def merge_rereads(self):
        """Each job read more than once (traces): its rows file becomes the per-point mean of the reads
        (consensus.py); the first read is kept as <job>.r1.rows."""
        import consensus
        rd, rep = self.w / "rows", {}
        for r2 in sorted(rd.glob("*.r2.rows")) + sorted(rd.glob("*.r3.rows")):
            job = r2.name.split(".r")[0]
            first, r1 = rd / f"{job}.rows", rd / f"{job}.r1.rows"
            if job in rep or not (first.exists() or r1.exists()):
                continue
            if not r1.exists():
                r1.write_text(first.read_text())
            reads = [r1.read_text()] + [p.read_text() for p in sorted(rd.glob(f"{job}.r[2-9].rows"))]
            b = consensus.best_base(reads)        # the read whose sampling the most others share
            text, st = consensus.merge(reads[b], *(t for i, t in enumerate(reads) if i != b))
            first.write_text(text)
            rep[job] = {"reads": len(reads), "base": b + 1, **st}
        if rep:
            self.log(f"re-reads merged: {json.dumps(rep)}")
        return rep

    # ------------------------------------------------------------------ stage 3: build
    def build(self, codes: dict) -> dict:
        import api as api_mod
        from cur import Doc
        gfile = next(self.f.glob("*.graph.json"))
        start = self.w / "graph.start.json"
        if start.exists():
            gfile.write_text(start.read_text())
        d = Doc(str(self.f))
        A = api_mod.Api(d, self.ix)
        self.last_api = A
        src = d.doc["nodes"]
        for n in src:
            if n["label"] == "Source":
                n["props"].update(text_version="version_of_record", peer_reviewed=True)
        exc = []
        for sec in SECTIONS + [k for k in codes if k not in SECTIONS]:
            ns = dict(A.namespace())
            src_code = codes.get(sec, "")
            if sec in self.dsl:
                src_code, notes = self.compile(sec, src_code)
                A.fixes.extend(f"{sec}.dsl {n}" for n in notes)
                # a line the compiler could not read is not dropped silently: the fix call gets it on its line
                self.dsl_problems[sec] = [f"error [{sec}.py:{m.group(1)}] this line was not read ({m.group(2)}); "
                                          "rewrite it in the line format" for n in notes
                                          for m in [re.match(r"line (\d+): (.*)", n)] if m and "skipped" in n]
            for start, chunk in chunks(src_code):
                try:
                    tree = ast.parse(chunk)
                except SyntaxError as e:
                    fixed = kw_last(chunk) if "positional argument follows keyword" in str(e.msg) else None
                    try:
                        tree = ast.parse(fixed) if fixed else None
                    except SyntaxError:
                        tree = None
                    if tree is None:
                        exc.append(f"error [{sec}.py:{start + (e.lineno or 1) - 1}] SyntaxError: {e.msg} (statement skipped)")
                        continue
                    A.fixes.append(f"{sec}.py:{start + (e.lineno or 1) - 1}: positional argument after keywords -> moved before them")
                ast.increment_lineno(tree, start - 1)
                for stmt in tree.body:
                    mod = ast.Module(body=[stmt], type_ignores=[])
                    try:
                        with contextlib.redirect_stdout(io.StringIO()):
                            exec(compile(mod, f"{sec}.py", "exec"), ns)
                    except Exception as e:  # noqa: BLE001
                        tb = e.__traceback__
                        ln = stmt.lineno
                        while tb is not None:
                            if tb.tb_frame.f_code.co_filename == f"{sec}.py":
                                ln = tb.tb_lineno
                            tb = tb.tb_next
                        exc.append(f"error [{sec}.py:{ln}] {type(e).__name__}: {str(e)[:300]}")
        ids = {n["id"] for n in d.doc["nodes"]}
        for n in d.doc["nodes"]:          # a Variable's `of` pointing at a record nobody made: leave it out
            o = n["props"].get("of")
            if isinstance(o, str) and o not in ids:
                del n["props"]["of"]
                A.fixes.append(f"{n['id']}: dangling of={o}")
        A.repair()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            summary = d.save()
        chk = json.loads((self.w / "check.json").read_text())
        mk = lambda e: (f"error [{d.made_at.get(e.get('record'), '')}] "
                        f"{str(e.get('record', '')).replace(self.prefix, '')}: {e.get('message')}")
        cerr = [mk(e) for e in chk["errors"]]
        live = {e.split("] ", 1)[1] for e in cerr}
        rec_msg = re.compile(r"^[a-z][\w-]*/[^ :]+: ")      # a per-record schema message from cur's _check_one
        kept = [p for p in d.problems if not rec_msg.match(p.split("] ", 1)[1]) or p.split("] ", 1)[1] in live]
        probs = list(dict.fromkeys(kept + [e for e in cerr if not any(
            e.split("] ", 1)[1] == p.split("] ", 1)[1] for p in kept)]))
        errs = exc + [p for p in probs if p.startswith("error")]
        # values whose number was moved to a neighbouring sentence
        summary.update(exceptions=len(exc), moved=len(A.moved), refused=len(A.refused), code_fixes=len(A.fixes),
                       errors=len(errs))
        per = {}
        for nid, w in d.made_at.items():
            per.setdefault(w.split(":")[0].replace(".py", ""), [0, 0])[0] += 1
        for w in A.made:
            per.setdefault(w.replace(".py", ""), [0, 0])[1] += 1
        summary["per_section"] = per
        self.d, self.A = d, A
        return {"summary": summary, "errors": errs, "warnings": [p for p in probs if p.startswith("warning")],
                "moved": A.moved, "refused": A.refused, "code_fixes": A.fixes}

    # ------------------------------------------------------------------ stage 4: fix
    def fix(self, codes: dict, errors: list[str], round_: int, extra: dict | None = None) -> dict:
        by = {}
        for e in errors:
            m = re.search(r"\[(\w+)\.py:(\d+)\]", e)
            sec = m.group(1) if m and m.group(1) in codes else None
            if sec is None:
                continue        # whole-graph findings without a line (REPORTED_IN etc.) follow from the others
            by.setdefault(sec, []).append(e)
        for sec, notes in (extra or {}).items():
            by.setdefault(sec, []).extend(notes)

        def collapse(lines):
            """Identical problems from one script line (a loop) once, with a count."""
            out, idx = [], {}
            for ln in lines:
                key = re.sub(r"\] \S+?: ", "] ", ln)
                key = re.sub(r"'[^']*'", "X", key)
                if key in idx:
                    out[idx[key]][1] += 1
                else:
                    idx[key] = len(out)
                    out.append([ln, 1])
            return [l + (f"  (x{n})" if n > 1 else "") for l, n in out]

        def one(sec):
            code = codes[sec]
            num = "\n".join(f"{i + 1:4d} {ln}" for i, ln in enumerate(code.splitlines()))
            task = f"""REGISTRY (id Label section | name)
{self.registry_text()}

TABLES
{self.tables_text()}

YOUR SECTION `{sec}` {"LINES" if sec in self.dsl else "CODE"} (line numbers added):
{num}

PROBLEMS reported by the build and the checks (file:line where the record was made):
{chr(10).join(collapse(by[sec])[:60])}

TASK: FIX. Output only edits, each replacing a line range of the {"section lines" if sec in self.dsl else "code"} above with new lines{" in the same line format (evidence only sentence ids after @)" if sec in self.dsl else ""}:
@@ <first line>-<last line>
<new lines (may be empty to delete; may be more lines than replaced)>
@@
Fix every problem with the smallest edit (a property the schema does not declare: move its content to `unmodeled` or
the right property; a wrong enum: pick an allowed value; a number not printed in the cited sentence: cite the
sentence that prints it, or drop the value; a reference to a record nobody makes: use a registry id). Output only
edit blocks."""
            if self.a.fix_model == "curator":
                out = self.ask(task, f"fix{round_}_{sec}", max_tokens=2500)
                new = apply_edits(code, out)
            else:
                new = None
            if new is None:      # the checker without reasoning (curator fixes tend to spend the whole budget reasoning)
                out = self.ask(task, f"fix{round_}_{sec}_chk", model=llm.CHECKER, max_tokens=4000)
                new = apply_edits(code, out)
            return sec, new

        with ThreadPoolExecutor(5) as ex:
            for sec, new in ex.map(one, [s for s in by if s in codes]):
                if new is not None:
                    codes[sec] = new
                    self.save_sec(sec, new)
        return codes

    # ------------------------------------------------------------------ stage 3b: completeness
    def more(self, parts: int = 3) -> dict:
        """Code lists every sentence with a number no recorded value cites; a model records the ones that are facts of
        this work (in `parts` parallel calls). Returns {"more1": code, ...}."""
        A = self.last_api
        used = A.used
        glob = {round(float(v["value"]), 6) for v in A.values if isinstance(v.get("value"), (int, float))}
        lines = []
        for sid, s in self.ix.sent.items():
            if self.ix.page_of(sid) in self.dump_pages:
                continue
            nums = [v for v in textidx.numbers_in(s) if (sid, round(v, 6)) not in used]
            # a sentence whose uncited numbers are all distinctive (a decimal, or >= 100) and recorded from another
            # sentence is a repeat; small integers (2 spectra, 32 scans, 4 layers) coincide too often to skip
            if nums and not all(round(v, 6) in glob and (v != int(v) or abs(v) >= 100) for v in nums):
                tag = ", ".join(f"{v:g}" + ("*" if round(v, 6) in glob else "") for v in nums)
                lines.append(f"{sid}: {s} || not cited: {tag}")
        recs = "\n".join(f"{n['id'].replace(self.prefix, '')} {n['label']} | {str(n['props'].get('name', ''))[:60]}"
                         for n in self.d.doc["nodes"] if n["label"] != "Source")
        k = max(1, (len(lines) + parts - 1) // parts)
        groups = [lines[i:i + k] for i in range(0, len(lines), k)]
        self.log(f"completeness: {len(lines)} sentences with uncited numbers, {len(groups)} calls")

        def one(gi, group=None, label=None):
            group = groups[gi] if group is None else group
            label = label or f"sec_more{gi + 1}"
            tabs = ""
            if gi == 0 and not label.endswith("_c") and self.dm.get("tables"):
                # table cells no built value records: this call only (the parallel calls see no tables)
                cited = {(e.get("locator") or "") for n in self.d.doc["nodes"] + self.d.doc["links"]
                         for e in (n.get("props") or {}).get("evidence") or [] if isinstance(e, dict)}
                tabs = (f"TABLES (cell grids; a numeric cell no built value records gets a line with sentence id "
                        f"tab:row:column, e.g. tab1:4:2; rows already cited: "
                        f"{', '.join(sorted(c for c in cited if 'Table' in c))[:600] or 'none'})\n{self.tables_text()}\n\n")
            task = f"""{tabs}RECORDS ALREADY BUILT (id Label | name)
{recs}

SENTENCES WITH NUMBERS NO RECORDED VALUE CITES YET (`*` = the same number is recorded from another sentence: usually a
repeat, skip it unless this sentence states a different fact)
{chr(10).join(group)}

TASK: COMPLETENESS. For each listed number that is a fact about THIS work (a condition, amount, purity, instrument or
measurement parameter, computational setting, count, result, computed quantity) write ONE line, nothing else:
<sentence id> | <built record id> | <property> | <key> | <number, or low..high for a range> | <unit> | <species/... or var/... it is about, or ->
e.g. `7.4 | test/fc-cu2o-j300 | faradaic_efficiency | fe_c2h4 | 43 | % | species/c2h4`
     `2.3 | prep/anneal | conditions | temperature | 450 | °C | -`
     `tab1:4:2 | test/cited-tab1-r4 | faradaic_efficiency | fe_co | 52.7 | % | species/co`   (a table cell: tab:row:column)
The property is one the record's label has (result_values for a result with no property of its own); the key is a
short snake_case name. Copy the number as printed; a number the sentence gives only as a bound (">12", "up to 5") or
not at all is skipped. Skip: literature values and citations, axis or legend text of figures, Miller indices,
author/affiliation numbers, equation numbers, numbers inside names or labels (O2, Cu 2p, 1 × 1 cm)."""
            out = self.ask(task, label, max_tokens=3000,
                           model=llm.CURATOR if self.a.more_model == "curator" else llm.CHECKER)
            if self.finish.get(label) != "length":
                return more_lines_to_code(out, self.ix.sent)
            # cut at the token cap: the last line may be partial; the sentences from the last one written on go to
            # a continuation call (at most two), so no listed sentence is dropped silently
            done = [ln for ln in strip_fences(out).splitlines()[:-1] if ln.strip()]
            sids = [ln.split(":")[0] for ln in group]
            # resume from the furthest of this group's sentences written (lines out of order, or on table cells and
            # sentences of other groups, left `last` outside the group and the continuation silently skipped);
            # a first call that wrote none of them (all table cells) reruns the whole group without the tables
            hit = [sids.index(w) for ln in done if (w := ln.split("|")[0].strip()) in sids]
            rest = group[max(hit):] if hit else (group if not label.endswith("_c") else [])
            code = more_lines_to_code("\n".join(done), self.ix.sent)
            if rest and label.count("_c") < 2 and (len(rest) < len(group) or not label.endswith("_c")):
                more = one(gi, rest, label + "_c")
                have = set(code.splitlines())
                code = "\n".join([code] + [c for c in more.splitlines() if c not in have])
            return code

        with ThreadPoolExecutor(len(groups)) as ex:
            outs = list(ex.map(one, range(len(groups))))
        res = {}
        for gi, code in enumerate(outs):
            res[f"more{gi + 1}"] = code
            (self.g / f"sec_more{gi + 1}.py").write_text(code)
        return res

    # ------------------------------------------------------------------ stage 4: value check
    def value_check(self) -> dict:
        """The checker reads each text value against its quote; returns {section: [problem lines]}."""
        items = []
        for n in self.d.doc["nodes"] + self.d.doc["links"]:
            p = n.get("props") or {}
            ev = {e.get("id"): e for e in p.get("evidence") or [] if e.get("id")}
            name = p.get("name") or n.get("label") or n.get("type")
            for k, v in p.items():
                for x in (v if isinstance(v, list) else [v]):
                    if isinstance(x, dict) and x.get("status") == "present" and "value" in x and x.get("evidence_ids"):
                        q = [ev[i] for i in x["evidence_ids"] if i in ev]
                        if not q or any(e.get("kind") == "figure" for e in q):
                            continue
                        items.append({"rec": n["id"].replace(self.prefix, ""), "name": str(name)[:70], "prop": k,
                                      "value": x.get("value"), "unit": x.get("unit"),
                                      "target": str(x.get("target", "")).replace(self.prefix, ""),
                                      "quote": " / ".join(e.get("quote", "")[:220] for e in q)})
        where = {}
        for n in self.d.doc["nodes"]:
            where[n["id"].replace(self.prefix, "")] = self.d.made_at.get(n["id"], "")
        chunks = [items[i:i + 70] for i in range(0, len(items), 70)]

        def one(ci):
            lines = "\n".join(f"{i}. [{it['rec']} | {it['name']}] {it['prop']} = {it['value']} {it['unit']}"
                              + (f" (target {it['target']})" if it['target'] else "") + f" <- \"{it['quote']}\""
                              for i, it in enumerate(chunks[ci]))
            sysm = ("You check a curated database against the paper's quotes. For each numbered line: does the quote "
                    "state this number, in this unit, for this record and property (right catalyst, potential, "
                    "product, quantity)? Report ONLY lines that are WRONG, one per line: `<n>: WRONG <short reason>`. "
                    "Do not list correct lines. Equivalent notation is fine. If none is wrong, answer `none`.")
            text, _ = llm.call(llm.CHECKER, (sysm, lines), label=f"check{ci}", max_tokens=1200)
            bad = []
            for ln in text.splitlines():
                m = re.match(r"^\s*(\d+)\s*[:.)-]\s*WRONG\b\s*(.+)", ln)
                if m and int(m.group(1)) < len(chunks[ci]):
                    it = chunks[ci][int(m.group(1))]
                    bad.append((it, m.group(2).strip()))
            return bad

        with ThreadPoolExecutor(6) as ex:
            res = [b for bs in ex.map(one, range(len(chunks))) for b in bs]
        out = {}
        for it, why in res:
            w = where.get(it["rec"], "")
            sec = w.split(".py")[0] if ".py" in w else "echem"
            out.setdefault(sec, []).append(f"value check [{w}] {it['rec']} {it['prop']} = {it['value']} {it['unit']}: "
                                           f"{why} (quote: {it['quote'][:150]!r})")
        (self.g / "value_check.json").write_text(json.dumps({"checked": len(items), "flagged": len(res),
                                                              "items": out}, indent=1))
        self.log(f"value check: {len(items)} values, {len(res)} flagged")
        return out

    # ------------------------------------------------------------------ stage 5: figures
    def figure_rows(self):
        """Complete the panel lines of every rows file, expand, check vector values, merge."""
        import consensus
        figs = {f["id"]: f for f in self.dm["figures"]}
        frags, report = [], {}
        panels = {k: v for k, v in self.vec.items() if vecpanels.extractable(v)}
        lp, vids = self.list_props(), [r[0] for r in self.registry if r[1] == "Variable"]
        # Variables a figure worker declared (`variable var/<slug> <quantity_kind> unit=<u> | <name>`): code creates them
        gfile = next(self.f.glob("*.graph.json"))
        g = json.loads(gfile.read_text())
        pre = next((m.group(1) for n in g["nodes"] for m in [re.match(r"^(.*/)(?:var|test|comp|species)/[^/]+$", n["id"])] if m), "")
        have = {n["id"] for n in g["nodes"]}
        texts, newvars, dimless = {}, [], set()
        for rows in sorted(p for p in (self.w / "rows").glob("*.rows") if not REREAD_FILE.search(p.name)):
            keep = []
            for ln in rows.read_text().splitlines():
                # a panel letter written in capitals or brackets (panel fig1A, panel fig2(b)) is the same panel
                ln = re.sub(r"^(\s*panel\s+)fig\s*(S?\d+)\s*\(?([A-Za-z])\)?(?=\s|$)",
                            lambda m: f"{m.group(1)}fig{m.group(2)}{m.group(3).lower()}", ln)
                m = re.match(r"^\s*(?:variable\s+)?(var/[A-Za-z0-9_-]+)\s+([a-z_]+)(\s.*?)?(?:\|\s*(.*))?$", ln)
                if not m:
                    keep.append(ln)
                    continue
                vid, qk, rest, name = m.groups()
                unit = (re.search(r'unit=("[^"]*"|\S+)', rest or "") or [None, ""])[1].strip('"')
                if unit in ("eV", "meV") and DIMLESS.search(f"{vid} {name or ''}"):
                    unit = "1"                         # a coefficient given an energy unit: dimensionless
                    dimless.add(vid)
                if pre + vid not in have:
                    have.add(pre + vid)
                    props = {"name": (name or vid.split("/")[1].replace("-", " ")).strip(), "scale": "quantitative",
                             "quantity_kind": qk, "origin": "curated"}
                    if unit:
                        props["unit"] = unit
                    g["nodes"].append({"id": pre + vid, "label": "Variable", "props": props})
                    newvars.append(vid)
                vids.append(vid)
            texts[rows] = "\n".join(keep) + "\n"
        moved = {}
        for rows in texts:
            texts[rows], n = fe_to_ca(texts[rows])
            if n:
                moved[rows.stem] = n
        fitted = {}
        for rows in texts:                             # a straight line drawn between readings is not a reading
            texts[rows], rep_f = consensus.drop_fitted(texts[rows])
            if rep_f:
                fitted[rows.stem] = rep_f
        if fitted:
            self.log(f"figure rows: series on one straight line (a line between readings, not the curve), inner points left out: {fitted}")
            report["fitted_dropped"] = fitted
        if moved:                                      # the rule vector Fig. 5 rows follow (vec_series_rows)
            self.log(f"figure rows: FE / yield readings on an LSV record moved to the CA record of their potential: {moved}")
            report["fe_to_ca"] = moved
        if dimless:                                    # rows of those variables: unit 1 as well
            pat = re.compile(r"\bvar=(" + "|".join(map(re.escape, sorted(dimless))) + r")\b")
            for rows, t in texts.items():
                texts[rows] = "\n".join(re.sub(r'\bunit=m?eV\b', "unit=1", ln) if pat.search(ln) else ln
                                         for ln in t.splitlines()) + "\n"
            self.log(f"figure rows: dimensionless coefficients given eV, set to unit 1: {sorted(dimless)}")
            report["dimensionless_fixed"] = sorted(dimless)
        if newvars:
            gfile.write_text(json.dumps(g, indent=1, ensure_ascii=False))
            self.log(f"figure rows: {len(newvars)} variables declared by figure workers: {newvars}")
        report["declared_variables"] = newvars
        # each Variable's own unit (graph records, incl. the ones just declared): fills a row that gives var= only
        vunit = {n["id"].replace(pre, ""): n["props"]["unit"] for n in g["nodes"]
                 if n["label"] == "Variable" and isinstance(n["props"].get("unit"), str) and n["props"]["unit"]}
        printed = self.printed_numbers(figs)
        def _one(rows):                               # one rows file -> its fragment (files run in parallel)
            text, bad = normalize_rows(texts[rows], panels, lp, vids, vunit)
            out, cur_panel = [], None
            for ln in text.splitlines():
                s = ln.strip()
                m = re.match(r"^panel\s+(fig(?:S)?\d+)([a-z]?)\b(.*)$", s)
                if m:
                    fid, pl, rest = m.groups()
                    f = figs.get(fid)
                    if not f:
                        bad.append(f"unknown figure {fid}")
                        cur_panel = None
                        continue
                    v = self.vec.get(f"{fid}{pl}") or {}
                    reg = v.get("region") or dict(vecpanels.panel_regions(f)).get(pl) or f["region"]
                    name = ("Supplementary Fig. " + fid[4:] if fid.startswith("figS") else "Fig. " + fid[3:]) + pl
                    kv = dict(re.findall(r'(\w+)=("[^"]*"|\S+)', rest))
                    vector = vecpanels.extractable(v)
                    axes = kv.get("axes") or (json.dumps(f"x ticks {v['axes'].get('x_ticks')}, y ticks "
                                                         f"{v['axes'].get('y_ticks')}") if vector else '"axes not given"')
                    out.append(f'panel "p. {f["page"]}, {name}" region={",".join(map(str, reg))}'
                               + (" reading=vector" if vector else "") + f' quote="{f["quote"]}" axes={axes}')
                    cur_panel = v if vector else None
                    continue
                if cur_panel is not None and s and not s.startswith(("defaults", "gap", "json", "#", "job")):
                    parts = s.split()
                    try:
                        val = float(parts[1])
                        if not vec_has(cur_panel, val) and val not in printed.get(fid, set()):
                            bad.append(f"{rows.name}: {s[:80]} -> number not in the vector data (dropped)")
                            continue
                    except (IndexError, ValueError):
                        pass
                out.append(ln)
            if not any(l.startswith("job ") for l in out):
                out.insert(0, f"job {rows.stem}")
            fixed = self.g / "rows" / rows.name
            fixed.parent.mkdir(exist_ok=True)
            fixed.write_text("\n".join(out) + "\n")
            frag = self.w / "frags" / f"{rows.stem}.json"
            frag.parent.mkdir(exist_ok=True)
            dropped = []
            for _ in range(4):
                r = subprocess.run([PY, str(HERE / "expand_rows.py"), str(fixed), str(self.f), "-o", str(frag)],
                                   capture_output=True, text=True)
                errs = re.findall(r"line (\d+): ([^\"]*)", r.stdout + r.stderr)
                if r.returncode == 0 or not errs:
                    break
                lines = fixed.read_text().splitlines()
                badn = {int(n) for n, _ in errs}
                dropped += [f"{lines[int(n) - 1][:100]} <- {m[:120]}" for n, m in errs if int(n) <= len(lines)]
                fixed.write_text("\n".join(l for i, l in enumerate(lines, 1) if i not in badn) + "\n")
            report[rows.name] = {"expand": (r.stdout + r.stderr).strip()[-600:], "bad": bad, "dropped": dropped}
            if frag.exists() and r.returncode == 0:
                frags.append(frag)
        with ThreadPoolExecutor(8) as ex:
            list(ex.map(_one, sorted(p for p in (self.w / "rows").glob("*.rows") if not REREAD_FILE.search(p.name))))
        gfile = next(self.f.glob("*.graph.json"))
        (self.w / "graph.after_text.json").write_text(gfile.read_text())
        frags.sort(key=lambda x: (not x.stem.startswith("vec-"), x.stem))     # exact vector values first
        report["renamed_ids"] = self.unique_value_ids(json.loads(gfile.read_text()), frags)
        merged = self.w / "graph.merged.json"
        r = subprocess.run([PY, str(HERE / "merge.py"), str(gfile)] + [str(x) for x in frags] +
                           ["-o", str(merged), "--keep-first", "--conflicts", str(self.w / "merge_conflicts.json")],
                           capture_output=True, text=True)
        report["merge"] = (r.stdout + r.stderr).strip()[-800:]
        unknown = set(re.findall(r"patch on unknown node (\S+?)\"", r.stdout))
        if r.returncode != 0 and unknown:             # merge.py lists only the first problems: every patch target
            have0 = {n["id"] for n in json.loads(gfile.read_text())["nodes"]}   # the graph lacks gets its stub
            new0 = {n.get("id") for x in frags for n in json.loads(x.read_text()).get("nodes", [])}
            unknown |= {p.get("node") for x in frags for p in json.loads(x.read_text()).get("patches", [])
                        if p.get("node") and p["node"] not in have0 and p["node"] not in new0}
        unknown = sorted(unknown)
        if r.returncode != 0 and unknown:
            # rows on a record the text stage never wrote: a minimal record of its siblings' type, named from the id
            g = json.loads(gfile.read_text())
            have = {n["id"] for n in g["nodes"]}
            stubs = []
            for nid in unknown:
                par = nid.rsplit("/", 1)[0] + "/"
                labs = Counter(n["label"] for n in g["nodes"] if n["id"].rsplit("/", 1)[0] + "/" == par)
                if nid not in have and labs:
                    lab = labs.most_common(1)[0][0]
                    # the caption title of the figure the rows cite fills the label's required text properties
                    quote = next((e.get("quote", "") for x in frags for p in json.loads(x.read_text()).get("patches", [])
                                  if p.get("node") == nid for e in p.get("evidence", []) if e.get("quote")), "")
                    title = re.sub(r"^.*?\|\s*", "", quote).split(".")[0].strip() or "not stated"
                    spec = self.d.spec if hasattr(self, "d") and hasattr(self.d, "spec") else None
                    if spec is None:
                        from cur import Doc
                        spec = Doc(str(self.f)).spec
                    sn = spec["nodes"].get(lab) or {}
                    props = {"name": nid.rsplit("/", 1)[1].replace("-", " ")}
                    props |= {k: title for k in sn.get("required", [])
                              if (sn.get("properties", {}).get(k) or {}).get("type") == "text"}
                    # other required properties (enums such as test_kind) from the sibling whose id is closest
                    slug = nid.rsplit("/", 1)[1]
                    sibs = [n for n in g["nodes"] if n["id"].rsplit("/", 1)[0] + "/" == par and n["label"] == lab]
                    best = max(sibs, key=lambda n: len(os.path.commonprefix([slug, n["id"].rsplit("/", 1)[1]])), default=None)
                    for k in sn.get("required", []):
                        if k not in props and best is not None and k in best.get("props", {}):
                            props[k] = best["props"][k]
                    g["nodes"].append({"id": nid, "label": lab, "props": props})
                    stubs.append(nid.rsplit("/", 2)[-2] + "/" + nid.rsplit("/", 1)[1])
            if stubs:
                gfile.write_text(json.dumps(g, indent=1, ensure_ascii=False))
                report["stub_records"] = stubs
                self.log(f"figure rows: stub records for rows on unknown records: {stubs}")
                r = subprocess.run([PY, str(HERE / "merge.py"), str(gfile)] + [str(x) for x in frags] +
                                   ["-o", str(merged), "--keep-first", "--conflicts",
                                    str(self.w / "merge_conflicts.json")], capture_output=True, text=True)
                report["merge"] = (r.stdout + r.stderr).strip()[-800:]
        if r.returncode != 0:
            # a fragment merge.py refuses (e.g. a list property that is not a list on the text record) is left out,
            # never all of them
            bad = {m for m in re.findall(r'"([\w-]+): ', r.stdout) if (self.w / "frags" / f"{m}.json") in frags}
            keep = [x for x in frags if x.stem not in bad]
            if bad and keep:
                report["merge_left_out"] = sorted(bad)
                self.log(f"figure rows: merge refused {sorted(bad)}; merging the other {len(keep)} fragments")
                r = subprocess.run([PY, str(HERE / "merge.py"), str(gfile)] + [str(x) for x in keep] +
                                   ["-o", str(merged), "--keep-first", "--conflicts",
                                    str(self.w / "merge_conflicts.json")], capture_output=True, text=True)
                report["merge"] = (r.stdout + r.stderr).strip()[-800:]
        if r.returncode == 0 and merged.exists():
            gfile.write_text(merged.read_text())
        (self.g / "figures.json").write_text(json.dumps(report, indent=1))
        self.log(f"figure rows: {len(frags)} fragments merged ({report['merge'][:200]})")
        return report

    def list_props(self) -> set:
        from cur import Doc
        try:
            spec = self.d.spec
        except AttributeError:
            spec = Doc(str(self.f)).spec
        return {k for n in list(spec["nodes"].values()) + [spec["common"]["node"]]
                for k, v in (n.get("properties") or {}).items() if isinstance(v, dict) and v.get("type") == "list"}

    def check(self) -> dict:
        r = subprocess.run(env.scale_cmd() + ["source", "check", str(self.f), "--derive-links"], capture_output=True, text=True,
                           cwd=tempfile.gettempdir())
        try:
            res = json.loads(r.stdout)
        except ValueError:
            res = {"ok": False, "raw": (r.stdout + r.stderr)[-2000:]}
        return res


RASTER_PROMPT = """Digitize the raster figure panels of job `{job}` into a rows file. Read each image once:
{images}

What to record (from the curation plan): {action}
Read EVERY plotted series and printed number in each image, also those the plan does not name (e.g. the H2 FE next
to NH3 and NO2-, every labelled point of a volcano or parity plot): put them on the registry record they belong to
and declare a Variable if none fits.

Write the rows file `{rows}` (one Write call), format:
panel <fig id><panel letter> axes="<y linear|log, the two ticks used; x ...>"
defaults prop=<faradaic_efficiency|partial_current_density|result_values> unit=<unit> target=<species id> var=<variable id> id=<value id template, may use {{x}}> def=<definition, may use {{x}}> errorbar=sd:<n> or errorbar=
<record id> <value> <uncertainty> x=<abscissa> [note="..."]
gap extraction_error <record id> about="..." context="..." consequence="..."
variable var/<slug> <quantity_kind> unit=<unit> | <name>   only when no registry Variable fits (e.g. a plotted
  free energy, peak position or resistance with no var/ in the registry): declare it once, then use var=var/<slug>.
- target= only for a per-species quantity (FE, partial current, yield of a product); leave it out otherwise.
  `defaults` may repeat within a panel (one per series); each replaces the keys it names.
- record ids, species and variable ids exactly from the registry below (result_values needs var=; declare a
  missing Variable with a `variable` line rather than leaving readings in a gap).
- calibrate each axis on two numbered ticks; uncertainty = the larger of the reading resolution and the spread of
  two readings, or the plotted error bar with errorbar=sd:<n> when the caption says SD of n measurements.
- curves/traces: read at regular x steps where the series can be told apart: a 1 h CA trace every 10 min
  (x=0,10,...,60 min, the first point included even where the trace is steep), a 12 h trace every 1 h, an LSV/HER
  curve at every 0.1 V; bars and points each at their x. Labelled points (volcano, scatter with element or alloy
  labels): one row per label, both coordinates (two `defaults` series, x and y variables), the label in note="".
- printed numbers on the figure (bar labels, inset tables, fit values, MAE) are values too, uncertainty = last digit.
- XRD/XPS: the position of each labelled peak (2θ in degree, binding energy in eV), uncertainty = reading resolution.
- units: copy the unit printed on the axis, legend or table header. Where none is printed (a parameter table):
  model energies (ΔE, ε, Δ) in eV; coefficients and weights (β, α, ratios, scaling factors) are dimensionless,
  unit=1. Never give a coefficient the energy unit of the rows next to it.
- read every value off its OWN curve, bar or point. Never compute a value from other panels, the caption or the text
  (e.g. an LSV current as partial current / FE), even when the result would agree with the drawing: a reading that
  is hard to make gets a larger uncertainty, not a computed number.
- a noisy trace is read at each x step (the centre of its band, the band's half-width as uncertainty); never a
  fitted line, trend or interpolation between two readings.
- points from other works (marked with a reference number or "Ref.", a literature comparison in a benchmark plot)
  are not this paper's runs: skip them (or a gap row saying so), never put them on a registry record.
- each value goes on the record of the measurement that drew it: LSV curve readings on an LSV test, CA trace readings
  on the CA test at that potential. If the registry has no record for that measurement (e.g. no LSV test for a
  comparison catalyst), use a new id in the registry's style (e.g. `test/lsv-au-nc`); code creates it. Never put an
  LSV reading on a CA test record.
- unreadable points: a gap row; never a guessed value; never measure micrographs.
- `panel` lines name the figure and panel only (e.g. `panel figS28b`); code adds locator, region and caption quote.
  For an SI figure without letters use `panel figS25`.
Run no commands (code checks and expands the rows). Reply with one line: the number of rows written.

Caption and page text (sentence ids):
{page_text}

REGISTRY (id Label section | name):
{registry}
""".replace("{py}", PY).replace("{expand}", str(HERE / "expand_rows.py"))


# ---------------------------------------------------------------------- utilities
def data_listing(text: str, min_chars: int = 15000, share: float = 0.6) -> bool:
    """A page of more than min_chars whose tokens are mostly numbers: a printed data listing, not prose or a table."""
    if len(text) < min_chars:
        return False
    toks = [t for t in text.split() if re.search(r"\w", t)]          # a table's | and - separators are not tokens
    return sum(bool(re.fullmatch(r"[-+−]?\d[\d.,eE+−-]*%?", t)) for t in toks) >= share * max(len(toks), 1)


def expand(pat: str) -> list[str]:
    m = re.search(r"\{([^{}]*)\}", pat)
    if not m:
        return [pat]
    body = m.group(1)
    r = re.fullmatch(r"(-?\d+)\.\.(-?\d+)", body)
    opts = [str(i) for i in range(int(r.group(1)), int(r.group(2)) + 1)] if r else body.split(",")
    out = []
    for o in opts:
        out += expand(pat[:m.start()] + o.strip() + pat[m.end():])
    return out


def chunks(code: str):
    """Top-level statements as (first line, text): a line at column 0 starts one, unless it closes a bracket or
    continues a compound statement (else/elif/except/finally). A syntax error then costs one statement."""
    lines = code.splitlines()
    out, start = [], None
    for i, ln in enumerate(lines):
        top = ln and not ln[0].isspace() and not ln.startswith((")", "]", "}", "#")) and \
            not re.match(r"^(else|elif|except|finally)\b", ln)
        if top and start is not None and not _open(lines[start:i]):
            out.append((start + 1, "\n".join(lines[start:i])))
            start = i
        elif top and start is None:
            start = i
    if start is not None:
        out.append((start + 1, "\n".join(lines[start:])))
    return out


def _open(block) -> bool:
    """Whether brackets are still open at the end of these lines (strings and comments ignored, roughly)."""
    depth = 0
    for ln in block:
        t = re.sub(r"(\"[^\"]*\"|'[^']*')", "", ln.split(" #")[0])
        depth += t.count("(") + t.count("[") + t.count("{") - t.count(")") - t.count("]") - t.count("}")
    return depth > 0


def more_lines_to_code(out: str, sents: dict) -> str:
    """Completeness lines `sid | record | property | key | number | unit | about` -> ADD(...) build code. A line whose
    sentence id is unknown, whose number is not a number, or that has too few fields is dropped."""
    code = []
    for line in strip_fences(out).splitlines():
        f = [x.strip().strip("`") for x in line.split("|")]
        tab = re.fullmatch(r"(tab\w*?\d+):(\d+)(?::\d+)?", f[0]) if f else None
        if len(f) < 6 or (f[0] not in sents and not tab) or not re.fullmatch(r"[\w./-]+", f[1]) \
                or not re.fullmatch(r"\w+", f[2]):
            continue
        sid, rec, prop, key, num, unit = f[:6]
        ev = f"R({tab.group(1)!r}, {int(tab.group(2))})" if tab else repr(sid)
        about = f[6] if len(f) > 6 else "-"
        m = re.fullmatch(r"([−\-]?\d*\.?\d+(?:[eE][−\-]?\d+)?)(?:\s*\.\.\s*([−\-]?\d*\.?\d+))?", num.replace(",", ""))
        if not m:
            continue
        lo = float(m.group(1).replace("−", "-"))
        kw = [f"id={re.sub(r'[^a-z0-9_]+', '_', key.lower()).strip('_') or 'v'!r}"]
        if m.group(2):
            hi = float(m.group(2).replace("−", "-"))
            kw += [f"lower={min(lo, hi)!r}", f"upper={max(lo, hi)!r}"]
        if about.startswith("species/") or about.startswith("material/") or about.startswith("sample/"):
            kw.append(f"target={about!r}")
        elif about.startswith("var/"):
            kw.append(f"variable={about!r}")
        code.append(f"ADD({rec!r}, {prop!r}, V({lo!r}, {unit!r}, {ev}, {', '.join(kw)}))")
    return "\n".join(code)


def strip_fences(t: str) -> str:
    t = t.strip()
    m = re.findall(r"```(?:python|py|text)?\s*\n(.*?)```", t, re.S)
    if m:
        return "\n".join(m)
    t = re.sub(r"^```[a-z]*\s*\n", "", t)          # an opening fence the model never closed
    return re.sub(r"\n```\s*$", "", t)


def apply_edits(code: str, out: str):
    """Edit blocks: a header line `@@ a-b` then the new lines, up to the next header or a bare `@@` line."""
    lines = code.splitlines()
    blocks, cur = [], None
    for ln in strip_fences(out).splitlines():
        m = re.match(r"^\s*@@\s*(\d+)\s*(?:-\s*(\d+))?\s*@?@?\s*$", ln)
        if m:
            cur = [int(m.group(1)), int(m.group(2) or m.group(1)), []]
            blocks.append(cur)
        elif re.match(r"^\s*@@\s*$", ln):
            cur = None
        elif cur is not None:
            cur[2].append(ln)
    if not blocks:
        return None
    for a, b, new in sorted(blocks, key=lambda x: -x[0]):
        while new and not new[-1].strip():
            new.pop()
        lines[a - 1:b] = new
    return "\n".join(lines)


KNOWN_ROW = {"prop", "unit", "target", "unres", "var", "id", "def", "as", "note", "x", "errorbar"}


def _ident(v):
    t = str(v).strip().lower().replace("-", "m").replace("+", "p").replace(".", "p")
    return re.sub(r"[^a-z0-9_]", "", t)


def vec_x(v: dict, val: float, rel=2e-3):
    """The abscissa of the drawn point whose ordinate is val (markers, bar tops, curve samples)."""
    yt = (v.get("axes") or {}).get("y_ticks") or [0, 1]
    tol = max(rel * abs(yt[-1] - yt[0]), 1e-9)
    xt = (v.get("axes") or {}).get("x_ticks") or []
    step = abs(xt[1] - xt[0]) if len(xt) > 1 else 0
    for s in (v.get("series") or {}).values():
        for key in ("markers", "hsegs"):
            for pt in s.get(key, []):
                if abs(pt[1] - val) <= tol:
                    x = pt[0]
                    if step and key == "hsegs":     # grouped bars sit beside their category: snap to the tick
                        x = min(xt, key=lambda t: abs(t - x))
                    return float(f"{x:.3g}")
        for r in s.get("rects", []):                # square marker symbols: the centre
            if abs((r[1] + r[2]) / 2 - val) <= tol:
                return float(f"{r[0]:.5g}")
        for c in s.get("curves", []):
            for k, y in (c.get("at_x") or {}).items():
                if abs(y - val) <= tol:
                    return float(k)
    return None


GENERIC_TOK = {"e", "ev", "g", "de", "dg", "var", "energy", "eV", "dft", "model", "1", "v", "vs", "rhe", "ads", "the"}


def _toks(t: str) -> set:
    return {w for w in re.split(r"[^a-z0-9]+", t.lower().replace("δ", " ").replace("Δ", " ")) if w} - GENERIC_TOK


def axis_var(title: str, chosen: str, var_ids: list) -> str:
    """The registry Variable an axis title names (ΔE *N (eV) -> var/ads-n), when exactly one matches by id tokens and
    the chosen one does not; otherwise the chosen one."""
    tt = _toks(re.sub(r"\(.*", "", title))         # the quantity, before its unit
    if not tt:
        return chosen
    hits = [v for v in var_ids if _toks(v.rsplit("/", 1)[-1]) and _toks(v.rsplit("/", 1)[-1]) <= tt]
    if len(hits) == 1 and chosen not in hits and not (_toks(chosen.rsplit("/", 1)[-1]) & tt):
        return hits[0]
    return chosen


def complete_series(text: str, panels: dict) -> str:
    """A panel with `series` statements for some legend colours but not for others that also have >= 3 symbols: the
    missing ones get a copy of a written statement, its legend label swapped in rec, id and def (e.g. CuPd -> Cu:
    test/lsv-cupd -> test/lsv-cu). Skipped when the label does not appear in the record id (no safe mapping)."""
    out, block, panel = [], [], None

    def flush():
        if panel is None:
            out.extend(block)
            return
        leg = panel.get("legend") or {}
        written = {}
        for ln in block:
            t = ln.split()
            if len(t) >= 3 and t[0] == "series":
                written.setdefault(t[1], (ln, t[2]))
        out.extend(block)
        if not written:
            return
        src = next(((c, ln, kind) for c, (ln, kind) in written.items() if c in leg), None)
        if src is None:
            return
        c0, ln0, kind = src
        l0 = leg[c0]
        for c1, l1 in leg.items():
            if c1 in written or len(vecpanels.points(panel, c1, kind)) < 3:
                continue
            rec0 = (re.search(r"\brec=(\S+)", ln0) or [None, ""])[1]
            slug0, slug1 = re.sub(r"\W+", "", l0.lower()), re.sub(r"\W+", "", l1.lower())
            rec1 = re.sub(rf"(?<=[/-]){re.escape(slug0)}(?=$|-)", slug1, rec0)
            if not slug0 or rec1 == rec0:
                continue
            ln1 = ln0.replace(f"series {c0} ", f"series {c1} ", 1).replace(f"rec={rec0}", f"rec={rec1}", 1)
            out.append(ln1)

    for ln in text.splitlines():
        m = re.match(r"^\s*panel\s+(fig(?:S)?\d+[a-z]?)", ln)
        if m:
            flush()
            block, panel = [], panels.get(m.group(1))
        block.append(ln)
    flush()
    return "\n".join(out) + "\n"


def expand_series(text: str, panels: dict, var_ids: list = ()) -> str:
    """`series <colour> <markers|squares> rec=<record> [xvar=<var> xid=.. xdef=..] <row keys>` -> one row per symbol of
    that colour in the panel's vector data (exact numbers, the code-matched point label in {label}); with xvar also
    one row for each symbol's x value (the x axis is itself a result)."""
    import shlex
    text = complete_series(text, panels)
    out, panel = [], None
    for ln in text.splitlines():
        st = ln.strip()
        m = re.match(r"^panel\s+(fig(?:S)?\d+[a-z]?)", st)
        if m:
            panel = panels.get(m.group(1))
        if st.startswith("curve ") and panel is not None:
            # `curve <colour> [piece=<n>] rec=<record> <row keys>` -> one row per sampled x of that curve (exact)
            try:
                toks = shlex.split(st)
            except ValueError:
                toks = shlex.split(re.sub(r"(?<=\w)'+|'(?=\s|$)", lambda m: "\u2032" * len(m.group(0)), st))
            kv = dict(t.split("=", 1) for t in toks[2:] if "=" in t)
            rec, piece = kv.pop("rec", ""), kv.pop("piece", "")
            cs = [c for c in vecpanels.merged_curves(panel, toks[1]) if c.get("at_x")]
            if piece.isdigit() and 1 <= int(piece) <= len(cs):
                cs = [cs[int(piece) - 1]]
            mca = re.match(r"^(.*/)?ca-([\w-]+?)-m\d+p\d+$", rec)
            if mca and "V" in str((panel.get("axis_titles") or {}).get("x", "")) and \
                    len({k for c in cs for k in c["at_x"]}) > 1:
                rec = f"{mca.group(1) or ''}lsv-{mca.group(2)}"      # a potential sweep is never one CA test
            yt = (panel.get("axes") or {}).get("y_ticks") or [0, 1]
            uy = 0.002 * abs(yt[-1] - yt[0])
            q = lambda d: " ".join(f"{k}={shlex.quote(v)}" for k, v in d.items() if v != "")
            seen = set()
            for c in cs:
                for xk, y in c["at_x"].items():
                    x = float(xk)
                    if round(x, 6) in seen:
                        continue
                    seen.add(round(x, 6))
                    out.append(f"{rec} {y:g} {uy:.3g} x={x:g} " + q(kv))
            continue
        if not st.startswith("series ") or panel is None:
            out.append(ln)
            continue
        try:
            toks = shlex.split(st)
        except ValueError:
            out.append(ln)
            continue
        if len(toks) < 3:
            continue
        colour, kind = toks[1], toks[2]
        kv = dict(t.split("=", 1) for t in toks[3:] if "=" in t)
        rec = kv.pop("rec", "")
        xvar, xid, xdef = kv.pop("xvar", ""), kv.pop("xid", ""), kv.pop("xdef", "")
        xunit = kv.pop("xunit", "")
        if "{x}" in kv.get("id", "") + kv.get("def", ""):
            xvar = ""                                 # x is the condition of each y value (a potential, a time), not a value
        percat = None
        mca = re.match(r"^(.*/)?ca-([\w-]+?)-m\d+p\d+$", rec)
        if mca and "V" in str(panel.get("axis_titles", {}).get("x", "")) + str(panel.get("axes", {}).get("x_title", "")):
            # symbols at several potentials are a sweep, never one fixed-potential CA test: the catalyst's LSV record
            # a current is read off the catalyst's LSV record (Fig. 5b: LSV current x FE); an FE or a yield is
            # measured by a CA test at each potential: each symbol goes on the CA record of its own potential
            xs = {round(x, 2) for x, _, _ in series_points(panel, colour, kind)}
            if len(xs) > 1:
                if "current" in kv.get("prop", "") or re.search(r"/j\b|/j-", kv.get("var", "")):
                    rec = f"{mca.group(1) or ''}lsv-{mca.group(2)}"
                else:
                    percat = (mca.group(1) or "", mca.group(2))
        at = panel.get("axis_titles") or {}
        for key, tk, idk, dk in (("var", "y", "id", "def"), ("xvar", "x", "xid", "xdef")):
            cur = kv.get(key) if key == "var" else xvar
            if cur and at.get(tk):
                new = axis_var(at[tk], cur, list(var_ids))
                if new != cur:                     # the axis title decides: id and definition follow the variable
                    head = re.sub(r"\s*\(.*", "", at[tk]).strip()
                    head = head[head.rfind("Δ"):] if "Δ" in head else head      # words of a neighbour panel before it
                    qty = head + (" (" + re.search(r"\(([^)]*)\)", at[tk]).group(1) + ")" if re.search(r"\(([^)]*)\)", at[tk]) else "")
                    olddef = kv.get(dk if key == "var" else "", "") if key == "var" else xdef
                    facet = " ".join(re.findall(r"\(\d{3}\)|\b\d{3}\b", olddef))      # (111), (100) surface facets
                    qty = qty + (f", {facet} facet" if facet else "")
                    old_slug, new_slug = cur.rsplit("/", 1)[-1].replace("-", "_"), new.rsplit("/", 1)[-1].replace("-", "_")
                    if key == "var":
                        kv["var"] = new
                        kv["id"] = kv.get("id", "v").replace(old_slug, new_slug)
                        kv["def"] = f"{qty}, {{label}}" if "{label}" in kv.get("def", "") else qty
                    else:
                        xvar, xid = new, xid.replace(old_slug, new_slug)
                        xdef = f"{qty}, {{label}}" if "{label}" in xdef else qty
        ax = panel.get("axes") or {}
        yt, xt = ax.get("y_ticks") or [0, 1], ax.get("x_ticks") or [0, 1]
        uy, ux = 0.002 * abs(yt[-1] - yt[0]), 0.002 * abs(xt[-1] - xt[0])
        q = lambda d: " ".join(f"{k}={shlex.quote(v)}" for k, v in d.items() if v != "")
        for x, y, lab in series_points(panel, colour, kind):
            if percat:                                # CA record at this symbol's potential: -0.2 V -> ca-<cat>-m0p2
                rec = f"{percat[0]}ca-{percat[1]}-{'m' if x < 0 else ''}{f'{abs(round(x, 2)):g}'.replace('.', 'p')}"
            out.append(f"{rec} {y:g} {uy:.3g} x={x:g} " + q({**kv, "label": lab}))
            if xvar:
                xk = {k: v for k, v in kv.items() if k not in ("id", "def", "var", "unit")}
                xk |= {"var": xvar, "unit": xunit or kv.get("unit", ""), "label": lab,
                       "id": xid or (kv.get("id", "v") + "_x"), "def": xdef or (kv.get("def", "") + " (x axis value)")}
                out.append(f"{rec} {x:g} {ux:.3g} y={y:g} " + q(xk))
    return "\n".join(out) + "\n"


def kw_last(code: str) -> str:
    """`L("TESTS", a, b, outcome="supports", "4.8")` is a SyntaxError (a positional argument after a keyword one);
    the meaning is clear, so in every call the positional arguments are moved before the keyword ones (their own
    order kept). Strings, brackets and nested calls are respected (tokenize). -> the repaired code."""
    import tokenize
    toks = list(tokenize.generate_tokens(io.StringIO(code).readline))
    lines = code.splitlines(keepends=True)
    offs = [0]
    for ln in lines:
        offs.append(offs[-1] + len(ln))
    pos = lambda t: offs[t[0] - 1] + t[1]
    edits, stack = [], []                         # stack of (is_call, open_pos, [arg spans], arg_start)
    prev = None
    for t in toks:
        if t.type == tokenize.OP and t.string in "([{":
            is_call = t.string == "(" and prev is not None and (prev.type == tokenize.NAME or prev.string in ")]")
            stack.append([is_call, pos(t.end), [], pos(t.end), 0])
        elif t.type == tokenize.OP and t.string == "," and stack:
            stack[-1][2].append((stack[-1][3], pos(t.start)))
            stack[-1][3] = pos(t.end)
        elif t.type == tokenize.OP and t.string in ")]}" and stack:
            is_call, _, spans, a0, _ = stack.pop()
            spans.append((a0, pos(t.start)))
            if is_call:
                args = [(a, b) for a, b in spans if code[a:b].strip()]
                kinds = [bool(re.match(r"\s*\w+\s*=(?!=)", code[a:b])) or code[a:b].strip().startswith("**")
                         for a, b in args]
                if any(k and not k2 for i, k in enumerate(kinds) for k2 in kinds[i + 1:]):
                    texts = [code[a:b].strip() for a, b in args]
                    order = [x for x, k in zip(texts, kinds) if not k] + [x for x, k in zip(texts, kinds) if k]
                    edits.append((args[0][0], args[-1][1], " " + ", ".join(order) if code[args[0][0]] == " " else ", ".join(order)))
        prev = t if t.type not in (tokenize.NL, tokenize.NEWLINE, tokenize.COMMENT) else prev
    outer = [e for e in edits if not any(o[0] <= e[0] and e[1] <= o[1] and o != e for o in edits)]
    for a, b, rep in sorted(outer, reverse=True):     # outermost only: one statement's call is rewritten once
        code = code[:a] + rep + code[b:]
    return code


def fe_to_ca(text: str) -> tuple:
    """Raster rows: an FE or a yield read at several potentials is measured by a CA test at each potential, never by
    the LSV sweep. A worker that put such rows on the catalyst's LSV record (`test/lsv-<cat>`, x a potential in V)
    gets each row moved to the CA record of its own potential (-0.2 V -> `test/ca-<cat>-m0p2`; code makes a stub
    record when the registry has none). Currents stay on the LSV record. -> (text, rows moved)."""
    out, dflt, xv, n = [], {}, False, 0
    for ln in text.splitlines():
        st = ln.strip()
        if st.startswith("panel "):
            dflt = {}
            m = re.search(r'axes=("[^"]*"|\S+)', st)
            xv = bool(m and re.search(r"\bx\b[^;]*\bV\b", m.group(1)))
            out.append(ln)
            continue
        try:
            toks = shlex.split(st)
        except ValueError:
            out.append(ln)
            continue
        if toks and toks[0] == "defaults":
            dflt.update(t.split("=", 1) for t in toks[1:] if "=" in t)
            out.append(ln)
            continue
        m = re.match(r"^(\S*?)lsv-([\w-]+)(\s.*)$", ln) if xv and toks else None
        if m:
            row = {**dflt, **dict(t.split("=", 1) for t in toks[1:] if "=" in t)}
            quantity = f"{row.get('prop', '')} {row.get('var', '')} {row.get('id', '')}".lower()
            fe = "faradaic" in quantity or re.search(r"\bfe\b|fe-|yield", quantity) \
                or re.search(r"mol\b.*h-1", row.get("unit", ""))
            try:
                x = float(row.get("x", ""))
            except ValueError:
                x = None
            if fe and x is not None and abs(x) <= 3 and round(x, 2) == x and "current" not in quantity:
                tag = f"{'m' if x < 0 else ''}{f'{abs(x):g}'.replace('.', 'p')}"
                out.append(f"{m.group(1)}ca-{m.group(2)}-{tag}{m.group(3)}")
                n += 1
                continue
        out.append(ln)
    return "\n".join(out) + "\n", n


def series_points(panel: dict, colour: str, kind: str) -> list:
    """[(x, y, label)] of one colour's symbols; a bar chart has none: then each coloured bar top (an hseg) is a point,
    its x snapped to the nearest x tick (grouped bars sit beside their category's tick, Fig. 5c/d)."""
    pts = vecpanels.points(panel, colour, kind)
    if pts:
        return pts
    ser = (panel.get("series") or {}).get(colour) or {}
    xt = sorted((panel.get("axes") or {}).get("x_ticks") or [])
    if not ser.get("hsegs") or len(xt) < 2:
        return []
    step = min(b - a for a, b in zip(xt, xt[1:]) if b > a) if len(set(xt)) > 1 else 1
    out, seen = [], set()
    for x, y, _w in ser["hsegs"]:
        t = min(xt, key=lambda v: abs(v - x))
        if abs(t - x) > 0.45 * step or round(t, 6) in seen:
            continue                                  # far from every tick, or a second segment on the same bar
        seen.add(round(t, 6))
        out.append((t, y, ""))
    return out


# a coefficient, never an energy: beta/alpha of a fitted model (Bayeschem, Tafel/transfer), ratios, scaling factors
# raster jobs whose plan names eye-read traces: read 1 + a.rereads times and averaged per point (consensus.py)
TRACE = re.compile(r"(?i)\b(?:CA|LSV|chronoamperometr\w*|chronopotentiometr\w*|polari[sz]ation|i-t|j-t|traces?|"
                   r"curves?)\b")
REREAD_FILE = re.compile(r"\.r\d\.rows$")
DIMLESS = re.compile(r"(?i)(?:\b|_|-)(?:beta|alpha)(?:\b|_|-|\d)|[βα]|coefficient|\bratio\b|scaling factor|weight factor")


def normalize_rows(text: str, panels: dict, list_props: set, var_ids: list, vunit: dict | None = None) -> tuple[str, list]:
    """Rows -> rows the expander accepts: per-row explicit id/def (templates filled, {i} = row number in the panel,
    a missing x taken from the vector point), unknown keys into the note, a single-valued prop -> result_values."""
    import shlex
    text = expand_series(text, panels, var_ids)
    out, notes, dflt, n_in_panel, panel, carry = [], [], {}, 0, None, {}
    for ln in text.splitlines():
        st = ln.strip()
        if not st or st.startswith(("#", "job ", "gap ", "json ")):
            out.append(ln)
            continue
        if st.startswith("panel "):
            # a later panel's defaults that leave out prop (or unit and var together) keep the previous panel's
            carry = {k: v for k, v in {**carry, **dflt}.items() if k in ("prop", "unit", "var")} if dflt or carry else {}
            dflt, n_in_panel = {}, 0
            m = re.match(r"^panel\s+(fig(?:S)?\d+[a-z]?)", st)
            panel = panels.get(m.group(1)) if m else None
            out.append(ln)
            continue
        try:
            toks = shlex.split(st)
        except ValueError:
            try:                                 # primes in unquoted text (Z'', 2θ'): typographic, then retry
                toks = shlex.split(re.sub(r"(?<=\w)'+|'(?=\s|$)", lambda m: "\u2032" * len(m.group(0)), st))
            except ValueError:
                notes.append(f"unparsable: {st[:80]}")
                continue
        def kvs(tokens):
            out, last = {}, None
            for t in tokens:
                k, sep, v = t.partition("=")
                if sep and re.fullmatch(r"\w+", k):
                    out[k], last = v, k
                elif last:                       # an unquoted value with spaces: "unit=mol g-1 h-1"
                    out[last] += " " + t
            return out
        if toks[0] == "defaults":
            dflt.update(kvs(toks[1:]))
            continue
        if len(toks) >= 3 and toks[2] in list_props and "=" not in toks[2]:
            toks[2] = f"prop={toks[2]}"          # a bare property name where the uncertainty goes
        if len(toks) >= 2 and (len(toks) == 2 or "=" in toks[2]):
            # no uncertainty column (a printed number): half a unit of its last printed digit
            dec = len(toks[1].split(".")[1]) if "." in toks[1] else 0
            toks.insert(2, f"{0.5 * 10 ** -dec:g}")
        if len(toks) < 3:
            notes.append(f"short row: {st[:80]}")
            continue
        rec, val, unc = toks[0], toks[1], toks[2]
        try:
            if float(unc) == 0:          # "± 0" is never right: same rule as a missing column
                dec = len(val.split(".")[1]) if "." in val else 0
                unc = f"{0.5 * 10 ** -dec:g}"
        except ValueError:
            pass
        kv = kvs(toks[3:])
        row = {**dflt, **kv}
        if "prop" not in row and "prop" in carry:
            row["prop"] = carry["prop"]
        if "unit" not in row and "var" not in row and "unit" in carry:
            row |= {k: carry[k] for k in ("unit", "var") if k in carry}
        if "unit" not in row and (vunit or {}).get(row.get("var", "")):
            row["unit"] = vunit[row["var"]]
        n_in_panel += 1
        try:
            fval = float(val)
        except ValueError:
            notes.append(f"not a number: {st[:80]}")
            continue
        if "x" not in row and panel is not None and any(re.search(r"\{(?!i\})\w+\}", str(row.get(k, ""))) for k in ("id", "def")):
            x = vec_x(panel, fval)
            if x is not None:
                row["x"] = f"{x:g}"
        row["i"] = str(n_in_panel)
        extra = {k: v for k, v in row.items() if k not in KNOWN_ROW and k != "i"}
        if row.get("prop") and row["prop"] != "-" and row["prop"] not in list_props:
            extra["property"] = row["prop"]
            row["prop"] = "result_values"
            if not row.get("var"):
                hint = extra["property"].split("_")[0]
                row["var"] = next((v for v in var_ids if hint[:1] in v and ("geo" in v or hint in v)), var_ids[0] if var_ids else "")
        try:
            for k in ("id", "def"):
                if k in row:
                    # a placeholder the row does not define ({t}, {pot}) stands for the abscissa when there is one
                    row[k] = re.sub(r"\{(\w+)\}", lambda m: (lambda key: (_ident(row[key]) if k == "id" else row[key])
                                    if key in row else f"{m.group(1)}")(m.group(1) if m.group(1) in row or "x" not in row
                                                                        else "x"), row[k])
        except Exception:  # noqa: BLE001
            pass
        if row.get("x") not in (None, ""):
            try:
                float(row["x"])
            except ValueError:                   # a label in x= (x=*N(100)): it named the value; not an abscissa
                extra["label"] = row.pop("x")
        if not row.get("id") and row.get("prop"):
            # no id in the row or its defaults: what it measures, of what, where (x) -> one id per row of the panel
            what = (row.get("var") or "").rsplit("/", 1)[-1] or (extra.get("property") or row["prop"])
            of = (row.get("target") or "").rsplit("/", 1)[-1]
            at = f"{'m' if row['x'].startswith('-') else ''}{row['x'].lstrip('-').replace('.', 'p')}" \
                if row.get("x") not in (None, "") else f"r{n_in_panel}"
            row["id"] = "_".join(x for x in (what, of, at) if x)
        if row.get("id"):
            row["id"] = re.sub(r"[^a-z0-9_]+", "_", row["id"].lower()).strip("_") or f"v{n_in_panel}"
        if extra:
            row["note"] = "; ".join(([row["note"]] if row.get("note") else []) + [f"{k}: {v}" for k, v in extra.items()])
        parts = [rec, val, unc] + [f"{k}={shlex.quote(str(v))}" for k, v in row.items() if k in KNOWN_ROW and v != ""]
        if "errorbar" in row and row["errorbar"] == "":
            parts.append("errorbar=")
        out.append(" ".join(parts))
    return "\n".join(out) + "\n", notes


def vec_has(v: dict, val: float, rel=2e-3) -> bool:
    span = 1.0
    yt = (v.get("axes") or {}).get("y_ticks") or []
    if len(yt) >= 2:
        span = abs(yt[-1] - yt[0])
    nums = []

    def walk(x):
        if isinstance(x, (int, float)):
            nums.append(float(x))
        elif isinstance(x, list):
            for y in x:
                walk(y)
        elif isinstance(x, dict):
            for y in x.values():
                walk(y)
    walk(v.get("series"))
    nums += [(r[1] + r[2]) / 2 for ser in (v.get("series") or {}).values() for r in ser.get("rects", [])]  # square markers
    if any(abs(n - val) <= max(rel * span, 1e-9) for n in nums):
        return True
    # half error bars (uncertainty column is checked elsewhere); differences of two numbers
    return False


def figure_prep(R, a):
    """Wait for the page-image reader's rows (and any re-reads), then measure the traces: none of it needs the text
    stage, so it runs beside it and only the merge waits for both."""
    need = {j["job"] for j in R.raster}
    t_end = now() + a.raster_wait
    while now() < t_end and not all((R.w / "rows" / f"{j}.rows").exists() for j in need):
        time.sleep(5)
    missing = [j for j in need if not (R.w / "rows" / f"{j}.rows").exists()]
    R.log(f"raster rows: {len(need) - len(missing)}/{len(need)} present" + (f"; missing {missing}" if missing else ""))
    rr = getattr(R, "rereads", [])
    while rr and now() < t_end and not all((R.w / "rows" / f"{j}.rows").exists() for j in rr):
        time.sleep(5)
    if rr:
        got = [j for j in rr if (R.w / "rows" / f"{j}.rows").exists()]
        R.log(f"raster re-reads: {len(got)}/{len(rr)} present")
        R.merge_rereads()
    if not a.no_measure:
        R.measure_traces()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--effort", default="low", help="curator reasoning effort for the skeleton and fix calls")
    ap.add_argument("--format", default="dsl", choices=["dsl", "python"],
                    help="section output: lines (dsl.py, fewer output tokens) or Python against api.py")
    ap.add_argument("--split-results", type=int, default=10 ** 6,
                    help="split the results section in two parallel calls when the registry has at least this many tests")
    ap.add_argument("--code-effort", default="low",
                    help="curator reasoning effort for section and vector calls (off = no reasoning; low, medium, high)")
    ap.add_argument("--raster-wait", type=int, default=900, help="seconds to wait for the vision worker's rows files")
    ap.add_argument("--no-measure", action="store_true", help="keep eye-read trace values (no rastertrace.py)")
    ap.add_argument("--rereads", type=int, default=0, help="extra independent reads of raster jobs that plot traces "
                    "(CA, LSV, curves); their rows are averaged per point (consensus.py); 0 = off")
    ap.add_argument("--no-raster", action="store_true")
    ap.add_argument("--fix-rounds", type=int, default=1)
    ap.add_argument("--fix-check-errors", action="store_true",
                    help="also send the check errors to the fix round (default: only the value check's findings; "
                         "fixgraph.py repairs the mechanical check errors)")
    ap.add_argument("--no-more", action="store_true", help="skip the completeness pass")
    ap.add_argument("--more-model", default="checker", choices=["checker", "curator"], help="model for the completeness pass")
    ap.add_argument("--fix-model", default="checker", choices=["checker", "curator"], help="model for the fix edits")
    ap.add_argument("--from-sections", action="store_true", help="reuse work/engine/sec_*.py, registry (debug)")
    ap.add_argument("--base-url", required=True, help="the OpenAI-compatible endpoint serving both models (…/v1)")
    ap.add_argument("--curator-model", required=True, help="the model that writes the records")
    ap.add_argument("--section-model", default="curator", choices=["curator", "checker"],
                    help="the model that writes the section code (checker: no reasoning, fewer output tokens)")
    ap.add_argument("--checker-model", required=True, help="the model that checks values, completes and fixes")
    ap.add_argument("--api-key-env", help="the environment variable that holds the endpoint's key")
    ap.add_argument("--api-key-name", default="llm_api_key", help="else its key's name in ~/.scale/sources/keys.txt")
    ap.add_argument("--slots", type=int, default=int(os.environ.get("SCALE_ENGINE_SLOTS", "9")),
                    help="concurrent calls to the endpoint at most (its key's session limit, less what others use)")
    a = ap.parse_args()
    key = llm.api_key(a.api_key_env, a.api_key_name)
    if not key:
        sys.exit(f"no key for the endpoint: set ${a.api_key_env or 'VAR'} (--api-key-env) or add "
                 f"`{a.api_key_name}: <key>` to ~/.scale/sources/keys.txt")
    llm.configure(a.base_url, key, a.slots, a.curator_model, a.checker_model)
    R = Run(Path(a.folder).resolve(), a)
    R.log("start")
    fig_thread = None
    if a.from_sections:
        reg = json.loads((R.g / "registry.json").read_text())
        R.registry, R.figplan = [tuple(x) for x in reg["registry"]], reg["figplan"]
        R.doc_map()
        codes = {s: strip_fences((R.g / f"sec_{s}.out").read_text()) for s in SECTIONS if (R.g / f"sec_{s}.out").exists()}
        if (R.g / "sec_results2.out").exists():
            codes["results2"] = strip_fences((R.g / "sec_results2.out").read_text())
        if a.format == "dsl":
            R.dsl |= set(codes)
        R.raster = []
        if not list((R.w / "rows").glob("vec-*.rows")):
            R.vector_rows()
    else:
        th = threading.Thread(target=R.doc_map)
        th.start()
        R.skeleton()
        th.join()
        R.plan_vector_panels()
        R.raster_jobs()
        if R.raster and not a.no_raster:
            rereads = []
            for j in R.raster:
                (R.g / "raster" / f"{j['job']}.md").write_text(R.raster_prompt(j))
                if a.rereads and TRACE.search(j["action"]):
                    for k in range(2, 2 + a.rereads):    # independent re-reads of eye-read traces (consensus.py)
                        (R.g / "raster" / f"{j['job']}.r{k}.md").write_text(R.raster_prompt(j, read=k))
                        rereads.append(f"{j['job']}.r{k}")
            (R.g / "raster" / "REREAD").write_text("\n".join(rereads))
            R.rereads = rereads
            R.log(f"raster re-reads (traces): {rereads}")
            (R.g / "raster" / "READY").write_text("\n".join(j["job"] for j in R.raster))
        if R.raster and not a.no_raster:
            fig_thread = threading.Thread(target=figure_prep, args=(R, a), daemon=True)
            fig_thread.start()
        with ThreadPoolExecutor(len(SECTIONS) + 2) as ex:
            parts = R.results_parts()
            futs = {s: ex.submit(R.section, s) for s in SECTIONS if not (parts and s == "results")}
            for k, tests in enumerate(parts):
                futs["results" if k == 0 else f"results{k + 1}"] = ex.submit(R.section, "results", (k, tests))
            if parts:
                R.log(f"results split in {len(parts)} calls ({', '.join(str(len(t)) for t in parts)} tests)")
            fv = ex.submit(R.vector_rows)
            codes = {s: f.result() for s, f in futs.items()}
            fv.result()
    R.times["sections_done"] = now() - R.t0
    res = R.build(codes)
    R.log(f"build: {json.dumps(res['summary'])}; {len(res['errors'])} errors")
    (R.g / "build0.json").write_text(json.dumps(res, indent=1))
    # the value-check fix edits existing sections and completeness adds new ones: independent, so the fix calls run
    # while completeness is still running and one build follows both
    fast = a.fix_rounds >= 1 and not a.fix_check_errors
    with ThreadPoolExecutor(2) as ex:
        fvc = ex.submit(R.value_check)
        fmore = ex.submit(R.more) if not a.no_more else None
        vc = fvc.result()
        for sec, probs in R.dsl_problems.items():   # unread section lines go to fix 1 with the value-check notes
            if probs:
                vc = dict(vc or {})
                vc[sec] = list(vc.get(sec, [])) + probs
        fixed = R.fix(dict(codes), [], 1, extra=vc) if fast and vc else None
        more = fmore.result() if fmore else {}
    if fast:
        before, per0 = dict(codes), res["summary"]["per_section"]
        if fixed:
            codes = fixed
        codes.update(more)
        res = R.build(codes)
        per1, reverted = res["summary"]["per_section"], []
        for sec in list(before):    # a fix that loses records or values of its section is undone
            a0, a1 = per0.get(sec, [0, 0]), per1.get(sec, [0, 0])
            if codes[sec] != before[sec] and (a1[0] < a0[0] - 2 or a1[1] < 0.95 * a0[1] - 1):
                codes[sec] = before[sec]
                R.save_sec(sec, before[sec])
                reverted.append(f"{sec} {a0}->{a1}")
        if reverted:
            R.log(f"fix 1: reverted {reverted}")
            res = R.build(codes)
        R.log(f"build with completeness and fix 1: {json.dumps(res['summary'])}; {len(res['errors'])} errors")
        (R.g / "build1.json").write_text(json.dumps(res, indent=1))
        vc = {}
    elif more:
        codes.update(more)
        res = R.build(codes)
        R.log(f"build with completeness: {json.dumps(res['summary'])}")
    for rnd in range(2 if fast else 1, a.fix_rounds + 1):
        errs = res["errors"] if a.fix_check_errors else []
        if not errs and not vc:
            break
        before, per0 = dict(codes), res["summary"]["per_section"]
        codes = R.fix(codes, errs, rnd, extra=vc)
        vc = {}
        res = R.build(codes)
        per1, reverted = res["summary"]["per_section"], []
        for sec in list(codes):     # a fix that loses records or values of its section is undone
            a0, a1 = per0.get(sec, [0, 0]), per1.get(sec, [0, 0])
            if codes[sec] != before[sec] and (a1[0] < a0[0] - 2 or a1[1] < 0.95 * a0[1] - 1):
                codes[sec] = before[sec]
                R.save_sec(sec, before[sec])
                reverted.append(f"{sec} {a0}->{a1}")
        if reverted:
            R.log(f"fix {rnd}: reverted {reverted}")
            res = R.build(codes)
        R.log(f"build after fix {rnd}: {json.dumps(res['summary'])}; {len(res['errors'])} errors")
        (R.g / f"build{rnd}.json").write_text(json.dumps(res, indent=1))
    R.times["text_done"] = now() - R.t0
    # figures: the rows were waited for and the traces measured in the background while the text stage ran
    if fig_thread is not None:
        fig_thread.join()
    R.figure_rows()
    gfile = next(R.f.glob("*.graph.json"))
    (R.w / "graph.before_fixgraph.json").write_text(gfile.read_text())
    chk, gfix = fixgraph.run(R.f)
    (R.g / "fixgraph.json").write_text(json.dumps(gfix, indent=1))
    R.log(f"fixgraph: {len(gfix)} mechanical repairs; check ok={chk.get('ok')}")
    R.times["end"] = now() - R.t0
    pc = subprocess.run([PY, str(HERE / "postcheck.py"), str(R.f), "--out", str(R.g / "postcheck.json")],
                        capture_output=True, text=True)
    usage = [json.loads(l) for l in open(llm.LEDGER)]
    summ = {"times_s": {k: round(v, 1) for k, v in R.times.items()},
            "calls": len(usage),
            "prompt_tokens": sum(u["prompt_tokens"] for u in usage),
            "cached_tokens": sum(u["cached_tokens"] for u in usage),
            "completion_tokens": sum(u["completion_tokens"] for u in usage),
            "reasoning_tokens": sum(u["reasoning_tokens"] for u in usage),
            "by_model": {m: {"calls": sum(1 for u in usage if u["model"] == m),
                             "in": sum(u["prompt_tokens"] for u in usage if u["model"] == m),
                             "out": sum(u["completion_tokens"] for u in usage if u["model"] == m)}
                         for m in sorted({u["model"] for u in usage})},
            "fixgraph_repairs": len(gfix),
            "check": {k: chk.get(k) for k in ("ok", "errors", "warnings") if k in chk},
            "check_errors": [str(e)[:300] for e in (chk.get("errors") or [])][:30],
            "postcheck": pc.stdout.strip()[-1500:]}
    if isinstance(summ["check"].get("errors"), list):
        summ["check"]["errors"] = len(summ["check"]["errors"])
    if isinstance(summ["check"].get("warnings"), list):
        summ["check"]["warnings"] = len(summ["check"]["warnings"])
    (R.g / "summary.json").write_text(json.dumps(summ, indent=1))
    (R.g / "log.txt").write_text("\n".join(R.log_lines))
    R.log(json.dumps(summ)[:1500])


if __name__ == "__main__":
    main()
