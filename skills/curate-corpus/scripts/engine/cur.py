#!/usr/bin/env python3
"""cur: a builder for one source's scale-catal graph. The curator's build script decides what to record; this
library does the bookkeeping that has one right answer, and checks each record as it is written.

    import sys; sys.path.insert(0, "<checkout>/skills/curate-corpus/scripts/engine")
    from cur import Doc
    d = Doc("<source folder>")                    # starts from the graph `scale source start` made (kept in work/)
    d.header(title="CuPd nanocubes nitrate reduction, 2022", description="<full reference; what was not examined>")
    e = d.ev("from NO3RR with a FE of 92.5% at")  # finds the page itself: locator "p. 7"; fails at once if not verbatim
    f = d.ev("The error bars correspond to the standard deviation", where="Fig. 5c")   # locator "p. 8, Fig. 5c"
    d.node("test/ca-cupd-m0p5", "CatalyticTest", e,
           name="NO3RR on CuPd/C at -0.5 V vs RHE, 1 h CA", test_kind="activity", driving_forces=["electro"],
           electrode_potential=d.val(-0.5, "V vs RHE", e),
           faradaic_efficiency=[d.val(92.5, "%", e, f, id="fe_nh3", target="species/nh3")])
    d.link("USES_CATALYST", "test/ca-cupd-m0p5", "sample/cupd-c", e, state="fresh")
    d.gap("absent_source_information", ["test/ca-cupd-m0p5"], about="...", context="...", consequence="...")
    d.save()                                       # writes graph + gap files, derives REPORTED_IN, runs the full check

What it does for you
- ids: record ids without the source prefix ("test/x" -> "<prefix>test/x"), also in target=, variable= and links;
  link ids; evidence ids per record ("e1", "e2", ...), and every value's `evidence_ids` from the evidence you pass it.
- evidence: `d.ev(quote)` finds the quote in the page texts (the same normalization as the verbatim check), sets the
  locator's page, and stops with the closest text when the quote is not verbatim. Several pages hold it: pass page=.
  A figure reading: `d.ev(caption quote, where="Fig. 5c", kind="figure", reading="vision", region=[...],
  transcription="...", note="...")`.
- values: `d.val(value, unit, *ev, **fields)`, `d.text(text, *ev, **fields)` (a text value), `d.nr(reason, **fields)`
  (not reported). Fields are the value object's own (as_reported, qualifier, uncertainty, target, variable, ...).
- checks while you write: each record is validated against the schema when it is added (unknown properties, enums,
  required properties, id form, units of a quantity kind, quotes); a reference to a record you add later is checked
  at save(). Problems are listed at save() with the line of your script that made the record.
- schema at hand: `d.describe("CatalyticTest")` prints the label's properties with types and allowed values;
  `d.describe("CatalyticTest", "control_mode")` one property; `d.find("Nafion")` the pages and lines holding a text.
- gaps: `d.gap(kind, records, about=, context=, consequence=, *ev)` writes the gap file in SCALE's format.
- `d.add(id, prop, *values)` appends to a list property of a record added earlier; `d.set(id, prop, value)` sets one.
- tables (from work/doc_map.json, made by doc_map.py; never retype a table's numbers):
  `d.table("tabS3")` -> the cell grid (row 0 is the header); `d.row_ev("tabS3", 2)` -> evidence for that row
  (quote = the row as printed, locator "p. S18, Supplementary Table 3, row <first cell>");
  `d.cell("tabS3", 2, "Cu(100)", "eV", id="dg_no2", ...)` -> a value from that cell: the number (and a printed
  "± u" as uncertainty, the printed text in as_reported when it differs), with the row's evidence. Column by header
  text or index. Check a row is the one you mean: `print(d.table("tabS3")[2])`.
"""
from __future__ import annotations

import inspect
import json
import os
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import env  # noqa: E402

SCALE_REPO = env.REPO
_PKG = env.import_scale_tools()
import warnings  # noqa: E402

warnings.filterwarnings("ignore")
curate, gaps_mod, pgraph, rights = (__import__(f"{_PKG}.{m}", fromlist=[m]) for m in ("curate", "gaps", "pgraph", "rights"))
_util = __import__(f"{_PKG}.util", fromlist=["util"])
match_text, write_canonical = _util.match_text, _util.write_canonical



def subscript_row(cells):
    """A chemical subscript split off by the grid: "Anode O FE (%) 100 | 2 | 100 ..." is O2 FE = 100, 100, ...: the
    row's first number went into the label and the lone subscript digit took its column."""
    if len(cells) >= 3 and re.fullmatch(r"[234]", cells[1].strip()) and re.search(r"\b(?:CO|O|H|N|NO|CH|C)\b", cells[0]):
        m = re.search(r"\s([−\-]?\d+(?:\.\d+)?)\s*$", cells[0])
        if m:
            return [cells[0][:m.start()].strip(), m.group(1)] + list(cells[2:])
    return list(cells)

class CurError(Exception):
    pass


class Ev(dict):
    """One evidence item; its id is given per record when the record is added."""


def _where():
    for fr in inspect.stack()[2:]:
        if not fr.filename.endswith("cur.py"):
            return f"{os.path.basename(fr.filename)}:{fr.lineno}"
    return "?"


class Doc:
    def __init__(self, folder: str, strict: bool = False, section: str | None = None):
        """section: build one section on top of the skeleton (work/graph.skeleton.json); d.save() then writes only
        this section's additions to work/sections/<section>.json (merged later by merge_sections.py) and checks
        the skeleton plus this section."""
        self.folder = Path(folder).resolve()
        brief = (self.folder / "BRIEF.md").read_text()
        self.prefix = re.search(r"Ids start `([^`]+)`", brief).group(1)
        self.source = re.search(r"the source is `([^`]+)`", brief).group(1)
        self.gpath = next(self.folder.glob("*.graph.json"))
        self.section = section
        if section:
            if not re.fullmatch(r"[a-z][a-z0-9-]*", section):
                raise CurError("section: lower-case letters, digits and -")
            start = self.folder / "work" / "graph.skeleton.json"
            if not start.exists():
                raise CurError("no work/graph.skeleton.json: the skeleton stage writes it first")
        else:
            start = self.folder / "work" / "graph.start.json"
            if not start.exists():
                shutil.copy(self.gpath, start)
        self.doc = json.loads(start.read_text())
        self.skeleton = json.loads(start.read_text()) if section else None
        self.base_ids = {n["id"] for n in self.doc["nodes"]}
        self.spec = pgraph.load_spec(pgraph.spec_for(SCALE_REPO, self.doc["graph"].get("schema_version"), None, self.doc))
        self.texts = rights.read_texts(self.folder / "work" / "texts", None, self.doc)
        self.pages = self._pages(self.texts.get(self.source, ""))
        self.strict = strict
        self.nodes = {n["id"]: n for n in self.doc["nodes"]}
        self.made_at: dict[str, str] = {}
        self.problems: list[str] = []
        self.gap_files: list[dict] = []
        self._link_n = 0
        dm = self.folder / "work" / "doc_map.json"
        self.doc_map = json.loads(dm.read_text()) if dm.exists() else {"figures": [], "tables": []}
        self.tables = {t["id"]: t for t in self.doc_map.get("tables", [])}

    # ------------------------------------------------------------------ ids and pages
    def rid(self, x: str) -> str:
        return x if re.match(r"^[a-z]+:", x) else self.prefix + x

    @staticmethod
    def _pages(text: str) -> list[tuple[str, str, str]]:
        parts = re.split(r"^\[page ([^\]]+)\]\s*$", text, flags=re.M)
        return [(parts[i], parts[i + 1], match_text(parts[i + 1])) for i in range(1, len(parts) - 1, 2)]

    def find(self, text: str, n: int = 8) -> None:
        """Print the pages and lines that hold a text (normalized as the verbatim check)."""
        m, shown = match_text(text), 0
        for page, raw, norm in self.pages:
            if m in norm:
                lines = [ln.strip() for ln in raw.splitlines() if match_text(text[:20]) in match_text(ln)]
                print(f"p. {page}: {(lines[0] if lines else '')[:160]}")
                shown += 1
                if shown >= n:
                    break
        if not shown:
            print(f"not found: {text!r}")

    def _closest(self, q: str) -> str:
        """Where a quote stops matching: the longest verbatim prefix, and the page text that follows it."""
        words = q.split()
        for k in range(len(words), 0, -1):
            pre = match_text(" ".join(words[:k]))
            for page, raw, norm in self.pages:
                i = norm.find(pre)
                if i < 0:
                    continue
                pos, acc = 0, 0          # walk the raw text until len(pre) normalized characters are consumed
                end = i + len(pre)
                while pos < len(raw) and acc < end:
                    acc += len(match_text(raw[pos]))
                    pos += 1
                return (f"verbatim up to {' '.join(words[:k])!r} on p. {page}; the page text there reads: "
                        f"{raw[max(0, pos - 40):pos + 60]!r}")
        return "no word of it is in the page texts"

    # ------------------------------------------------------------------ evidence and values
    def ev(self, quote: str, where: str | None = None, page: str | None = None, kind: str = "text", **extra) -> Ev:
        """An evidence item whose locator page is found from the quote. where: the rest of the locator
        ("Fig. 5c", "Supplementary Table 3, row *NO3", "Methods, Electrochemical measurements")."""
        m = match_text(quote)
        hits = [p for p, _, norm in self.pages if m and m in norm]
        if page is not None:
            page = str(page).replace("p. ", "")
            if page not in hits:
                self._problem(f"quote not on p. {page}: {quote!r} ({'found on p. ' + ', '.join(hits) if hits else self._closest(quote)})")
        elif not hits:
            self._problem(f"quote not verbatim: {quote!r}: {self._closest(quote)}")
            page = "?"
        elif len(hits) > 1 and len(m) < 40:
            page = hits[0]
            if len(hits) <= 4:
                self._problem(f"quote {quote!r} is on several pages ({', '.join(hits)}): pass page= (used p. {page})",
                              warn=True)
        else:
            page = hits[0]
        e = Ev(source=self.source, locator=f"p. {page}" + (f", {where}" if where else ""), kind=kind, quote=quote)
        e.update(extra)
        return e

    def val(self, value, unit: str, *evs: Ev, **fields) -> dict:
        v = {"status": "present", "value": value, "unit": unit, **fields}
        v["_ev"] = list(evs)
        return v

    def text(self, text: str, *evs: Ev, **fields) -> dict:
        v = {"status": "present", "text_value": text, **fields}
        v["_ev"] = list(evs)
        return v

    def nr(self, reason: str = "not_stated_in_source", **fields) -> dict:
        return {"status": "not_reported", "missing_reason": reason, **fields}

    # ------------------------------------------------------------------ tables
    def table(self, tid: str) -> list[list[str]]:
        t = self.tables.get(tid)
        if t is None:
            self._problem(f"no table {tid!r} in work/doc_map.json (tables: {', '.join(self.tables)})")
            return []
        return [subscript_row(r["cells"]) for r in t["rows"]]

    def _tname(self, tid: str) -> str:
        m = re.match(r"tab(S?)(\d+)", tid)
        return (f"Supplementary Table {m.group(2)}" if m.group(1) else f"Table {m.group(2)}") if m else tid

    def row_ev(self, tid: str, i: int) -> Ev:
        t = self.tables.get(tid)
        if t is None or not (0 <= i < len(t["rows"])):
            self._problem(f"row_ev: no row {i} in table {tid!r}")
            return Ev(source=self.source, locator="p. ?", kind="text", quote="")
        r = t["rows"][i]
        where = f"{self._tname(tid)}, row {r['cells'][0] or i}"
        if r["quotable"]:
            return self.ev(r["text"], where=where, page=t["page"])
        # not verbatim as a whole row (merged cells, symbols): quote the longest verbatim run of cells
        cells = [c for c in r["cells"] if c]
        for k in range(len(cells), 0, -1):
            for j in range(0, len(cells) - k + 1):
                q = " ".join(cells[j:j + k])
                if match_text(q) in dict((p, n) for p, _, n in self.pages).get(t["page"], "") and len(q) >= 3:
                    return self.ev(q, where=where, page=t["page"])
        # cells garbled by the grid (rotated or merged tables): the longest verbatim run of the row's words
        page_norm = dict((p, n) for p, _, n in self.pages).get(t["page"], "")
        words = r["text"].split()[:120]
        best = ""
        for j in range(len(words)):
            for k in range(len(words), j + max(2, len(best.split())), -1):
                q = " ".join(words[j:k])
                if len(q) > len(best) and match_text(q) in page_norm:
                    best = q
                    break
        if len(best) >= 12:
            return self.ev(best, where=where, page=t["page"])
        self._problem(f"row_ev: row {i} of {tid} has no verbatim text; quote it yourself with d.ev(...)")
        return Ev(source=self.source, locator=f"p. {t['page']}, {where}", kind="text", quote=r["text"])

    def cell(self, tid: str, i: int, col, unit: str, **fields) -> dict:
        """A value from table cell (row i, column col: header text or index) with the row's evidence."""
        rows = self.table(tid)
        if not rows or i >= len(rows):
            return self.nr("not_curated", note=f"no row {i} in {tid}")
        hdr = rows[0]
        j = col if isinstance(col, int) else next((k for k, h in enumerate(hdr) if str(col).lower() in h.lower()), None)
        if j is None or j >= len(rows[i]):
            self._problem(f"cell: no column {col!r} in {tid} (header {hdr})")
            return self.nr("not_curated")
        txt = rows[i][j]
        m = re.match(r"^\s*([−\-–]?\d+(?:\.\d+)?(?:[eE][−\-]?\d+)?)\s*(?:±\s*(\d+(?:\.\d+)?))?\s*$", txt)
        if not m:
            self._problem(f"cell: {tid} row {i} column {hdr[j]!r} is {txt!r}, not a number (± u): give the value yourself")
            return self.nr("not_curated")
        val = float(m.group(1).replace("−", "-").replace("–", "-"))
        val = int(val) if val.is_integer() and "." not in m.group(1) else val
        v = self.val(val, unit, self.row_ev(tid, i), **fields)
        if m.group(2):
            v.setdefault("uncertainty", float(m.group(2)))
            v.setdefault("uncertainty_kind", "plus_minus_unspecified")
        if txt.strip() != m.group(1) and "as_reported" not in fields:
            v["as_reported"] = txt.strip()
        return v

    # ------------------------------------------------------------------ records
    def _resolve(self, props: dict, evs: list[Ev], existing: list | None = None) -> dict:
        """Give evidence items ids (reusing the record's existing items: same body, same id), collect them in
        props.evidence, set each value's evidence_ids, and prefix the record references in target/variable."""
        items = [dict(o) for o in (existing or [])]
        body = lambda e: json.dumps({k: v for k, v in e.items() if k != "id"}, sort_keys=True)
        keys = {body(o): o["id"] for o in items if o.get("id")}
        used = set(keys.values())

        def eid(e: Ev) -> str:
            if not isinstance(e, Ev):
                raise CurError(f"evidence must come from d.ev(...), got {type(e).__name__}")
            k = body(e)
            if k not in keys:
                i = len(used) + 1
                while f"e{i}" in used:
                    i += 1
                keys[k] = f"e{i}"
                used.add(keys[k])
                it = dict(e)
                it["id"] = keys[k]
                items.append(it)
            return keys[k]

        for e in evs:
            eid(e)

        def walk(x):
            if isinstance(x, dict):
                if "_ev" in x:
                    ids = [eid(e) for e in x.pop("_ev")]
                    if ids:
                        x["evidence_ids"] = list(dict.fromkeys(list(x.get("evidence_ids") or []) + ids))
                for k in ("target", "variable"):
                    if isinstance(x.get(k), str):
                        x[k] = self.rid(x[k])
                for v in x.values():
                    walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)

        walk(props)
        if items:
            props["evidence"] = items
        return props

    def node(self, id: str, label: str, *evs: Ev, **props) -> str:
        nid = self.rid(id)
        if nid in self.nodes:
            self._problem(f"record {nid} added twice (first at {self.made_at.get(nid)})")
            return nid
        n = {"id": nid, "label": label, "props": self._resolve(props, list(evs))}
        self.doc["nodes"].append(n)
        self.nodes[nid] = n
        self.made_at[nid] = _where()
        self._check_one(n)
        return nid

    def add(self, id: str, prop: str, *values) -> None:
        n = self.nodes.get(self.rid(id))
        if n is None:
            self._problem(f"add: no record {self.rid(id)} yet")
            return
        props = n["props"]
        tmp = self._resolve({prop: list(values)}, [], props.get("evidence"))
        props.setdefault(prop, []).extend(tmp[prop])
        if "evidence" in tmp:
            props["evidence"] = tmp["evidence"]
        self._check_one(n)

    def set(self, id: str, prop: str, value, *evs: Ev) -> None:
        n = self.nodes.get(self.rid(id))
        if n is None:
            self._problem(f"set: no record {self.rid(id)} yet")
            return
        tmp = self._resolve({prop: value}, list(evs), n["props"].get("evidence"))
        n["props"][prop] = tmp[prop]
        if "evidence" in tmp:
            n["props"]["evidence"] = tmp["evidence"]
        self._check_one(n)

    def link(self, type: str, source: str, target: str, *evs: Ev, **props) -> str:
        self._link_n += 1
        lid = f"{self.prefix}link/{self.section + '/' if self.section else ''}{self._link_n}"
        pr = self._resolve(dict(props), list(evs))
        if "evidence_ids" not in json.dumps({k: v for k, v in pr.items() if k != "evidence"}):
            for it in pr.get("evidence") or []:   # a link's evidence items need no ids unless a value cites them
                it.pop("id", None)
        self.doc["links"].append({"id": lid, "type": type, "source": self.rid(source), "target": self.rid(target),
                                  "props": pr})
        self.made_at[lid] = _where()
        return lid

    def header(self, **fields) -> None:
        g = self.doc["graph"]
        g.setdefault("data_status", "research_data")
        g.setdefault("follows_domains", ["catalysis"])
        g.update(fields)

    # ------------------------------------------------------------------ gaps
    def gap(self, kind: str, records: list[str], *evs: Ev, about: str, context: str = "", consequence: str = "",
            candidate_mappings: list | None = None) -> str:
        recs = [self.rid(r) for r in records]
        ev_items = [dict(e) for e in evs]
        try:
            g = gaps_mod.make_gap(kind, record=recs[0], about=about, detected_by="curate-corpus",
                                  schema=f"scale-catal {self.doc['graph'].get('schema_version')}", context=context,
                                  evidence=ev_items, consequence=consequence, candidate_mappings=candidate_mappings,
                                  access={"level": "public" if self._open() else "institution",
                                          "note": "from the source's rights class"})
        except Exception as e:
            self._problem(f"gap: {e}")
            return ""
        g["records"] = recs
        self.gap_files.append(g)
        return g["id"]

    def _open(self) -> bool:
        try:
            return "class: open" in (self.folder / "rights.yaml").read_text()
        except OSError:
            return False

    # ------------------------------------------------------------------ schema at hand
    def describe(self, label: str, prop: str | None = None) -> None:
        """Print a label's (or edge's) properties with their types and allowed values, short; or one property's
        full contract. Uses `scale graph describe` (inheritance merged), cached."""
        import subprocess
        cache = getattr(self, "_desc", {})
        self._desc = cache
        if label not in cache:
            r = subprocess.run(env.scale_cmd() + ["graph", "describe", label, "--domain", "catalysis"], capture_output=True, text=True)
            try:
                cache[label] = json.loads(r.stdout)
            except ValueError:
                print(f"no label or edge {label!r}: {r.stderr.strip()[:200]}")
                return
        d = cache[label]
        L = (d.get("labels") or {}).get(label) or (d.get("edges") or {}).get(label) or d
        props = L.get("properties") or {}
        if prop:
            print(f"{label}.{prop}: {props.get(prop, 'not declared')}"[:3000])
            chk = ((d.get("checklist") or {}).get("labels") or {}).get(label)
            return
        print(f"{label}: required {L.get('required') or []}")
        for k, v in props.items():
            typ, _, desc = str(v).partition(" — ")
            print(f"  {k}: {typ[:200]}")

    # ------------------------------------------------------------------ checking
    def _problem(self, msg: str, warn: bool = False) -> None:
        line = f"{'warning' if warn else 'error'} [{_where()}] {msg}"
        if self.strict and not warn:
            raise CurError(line)
        self.problems.append(line)

    def _check_one(self, n: dict) -> None:
        mini = {k: v for k, v in self.doc.items() if k not in ("nodes", "links")}
        mini["nodes"] = [x for x in self.doc["nodes"] if x["id"] in self.base_ids and x["id"] != n["id"]] + [n]
        mini["links"] = []
        rep = pgraph.validate(mini, self.spec, self.texts or None)
        for e in rep.errors:
            msg = e.get("message", "")
            if e.get("record") == n["id"] and "does not resolve" not in msg and "REPORTED_IN" not in msg:
                self._problem(f"{n['id'].replace(self.prefix, '')}: {msg}")

    def _write_gaps(self, manifest_name: str) -> None:
        gdir = self.folder / "work" / "gaps"
        gdir.mkdir(parents=True, exist_ok=True)
        manifest = gdir / manifest_name
        try:
            for f in json.loads(manifest.read_text()):
                (gdir / f).unlink(missing_ok=True)
        except (OSError, ValueError):
            pass
        names = []
        for g in self.gap_files:
            (gdir / f"{g['id']}.json").write_text(json.dumps(g, indent=1, ensure_ascii=False))
            names.append(f"{g['id']}.json")
        manifest.write_text(json.dumps(names))

    def _fragment(self) -> dict:
        """This section's additions to the skeleton: new nodes and links, and patches to skeleton records."""
        old_nodes = {n["id"]: n for n in self.skeleton["nodes"]}
        old_links = {x["id"] for x in self.skeleton["links"]}
        frag = {"section": self.section, "nodes": [], "links": [], "patches": []}
        for n in self.doc["nodes"]:
            if n["id"] not in old_nodes:
                frag["nodes"].append(n)
                continue
            op, np_ = old_nodes[n["id"]].get("props") or {}, n.get("props") or {}
            patch = {"node": n["id"], "set": {}, "append": {}}
            for k, v in np_.items():
                if k not in op:
                    patch["set"][k] = v
                elif op[k] == v:
                    continue
                elif isinstance(v, list) and isinstance(op[k], list) and v[:len(op[k])] == op[k]:
                    patch["append"][k] = v[len(op[k]):]
                else:
                    self._problem(f"{n['id'].replace(self.prefix, '')}: this section changed the skeleton's {k!r}; "
                                  "a section only adds (new properties, or items appended to a list)")
            if patch["set"] or patch["append"]:
                frag["patches"].append(patch)
        frag["links"] = [x for x in self.doc["links"] if x["id"] not in old_links and x.get("type") != "REPORTED_IN"]
        return frag

    def save(self) -> dict:
        """Write the graph and gap files, derive the REPORTED_IN links and run the full check; print a summary.
        In section mode: write work/sections/<section>.json and check the skeleton plus this section."""
        if self.section:
            return self._save_section()
        doc = self.doc
        doc["links"] = [e for e in doc["links"] if e.get("type") != "REPORTED_IN"] + pgraph.derive_reported_in(doc)
        write_canonical(self.gpath, doc)
        gdir = self.folder / "work" / "gaps"
        gdir.mkdir(parents=True, exist_ok=True)
        manifest = gdir / ".cur_written.list"
        try:
            for f in json.loads(manifest.read_text()):
                (gdir / f).unlink(missing_ok=True)
        except (OSError, ValueError):
            pass
        names = []
        for g in self.gap_files:
            (gdir / f"{g['id']}.json").write_text(json.dumps(g, indent=1, ensure_ascii=False))
            names.append(f"{g['id']}.json")
        manifest.write_text(json.dumps(names))
        res = curate.check(self.folder, SCALE_REPO)
        (self.folder / "work" / "check.json").write_text(json.dumps(res, indent=1, ensure_ascii=False, default=str))
        where = lambda rid: self.made_at.get(rid, "")
        errs = [f"error [{where(e.get('record'))}] {str(e.get('record', '')).replace(self.prefix, '')}: {e.get('message')}"
                for e in res["errors"]]
        errs = [e for e in errs if not any(e.split("] ", 1)[1] == p.split("] ", 1)[1] for p in self.problems)]
        seen, out = set(), []
        for p in self.problems + errs:
            if p not in seen:
                seen.add(p)
                out.append(p)
        n_err = sum(1 for p in out if p.startswith("error"))
        summary = {"ok": res["ok"] and n_err == 0, "nodes": len(doc["nodes"]), "links": len(doc["links"]),
                   "gaps": len(self.gap_files), "errors": n_err, "warnings": len(res["warnings"]),
                   "cap_ok": res["cap"]["ok"]}
        print(json.dumps(summary))
        for p in out[:40]:
            print(p[:400])
        if len(out) > 40:
            print(f"... {len(out) - 40} more (work/check.json)")
        return summary

    def _save_section(self) -> dict:
        doc = self.doc
        doc["links"] = [e for e in doc["links"] if e.get("type") != "REPORTED_IN"] + pgraph.derive_reported_in(doc)
        frag = self._fragment()
        out_dir = self.folder / "work" / "sections"
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"{self.section}.json").write_text(json.dumps(frag, indent=1, ensure_ascii=False))
        self._write_gaps(f".cur_written_{self.section}.list")
        rep = pgraph.validate(doc, self.spec, self.texts or None)
        where = lambda rid: self.made_at.get(rid, "")
        errs = [f"error [{where(e.get('record'))}] {str(e.get('record', '')).replace(self.prefix, '')}: {e.get('message')}"
                for e in rep.errors]
        errs = [e for e in errs if not any(e.split("] ", 1)[1] == p.split("] ", 1)[1] for p in self.problems)]
        out = list(dict.fromkeys(self.problems + errs))
        n_err = sum(1 for p in out if p.startswith("error"))
        summary = {"ok": n_err == 0, "section": self.section, "new_nodes": len(frag["nodes"]),
                   "new_links": len(frag["links"]), "patched_skeleton_records": len(frag["patches"]),
                   "gaps": len(self.gap_files), "errors": n_err, "warnings": len(rep.warnings)}
        print(json.dumps(summary))
        for p in out[:40]:
            print(p[:400])
        return summary
