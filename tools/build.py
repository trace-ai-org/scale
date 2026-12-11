"""A small build API over one curation folder: records, links and values written as calls, evidence cited by
sentence id or table cell, everything checked against the pinned schema before anything is written.

    from scale.build import Builder
    b = Builder(folder)
    cat = b.N("catalyst/cu-zno", "Catalyst", "3.2", name="Cu/ZnO")
    test = b.N("test/t1", "CatalyticTest", "4.1",
               conditions={"temperature": b.V(250, "°C", "4.1")},
               result_values=[b.C("tab1", 2, "Conversion", "%", id="conversion")])
    b.L("TESTS", test, cat, "4.1")
    b.write()                  # through CurationTools.upsert: the quotes come from the cited sentences

It is the layer a fixed sequence of model calls (or a person's script) writes against, instead of JSON by hand:

- evidence is a sentence id of the page texts (``"7.3"``, ``"S2.4"``; :mod:`scale.sentences`). A value's evidence is
  quoted around its printed number, a record's whole; :meth:`CurationTools.upsert` makes the quote, the locator and
  the copyright cap exactly as it does for the agent tools;
- a table cell is read from the document map (``scale source map``: ``work/tables/*.tsv``) by table, row and column;
  its evidence is the table (``kind: table``, the row quoted when it is verbatim in the page text). When the column's
  header prints a power of ten (``column_factors``), the value is the printed cell times it, the cell kept as
  ``as_reported`` and the header named in the note;
- record ids are written short (``catalyst/cu-zno``) and placed in the source's namespace; a link gets the next free
  ``link/<n>``;
- a value's evidence goes on its record and the value names it (``evidence_ids``), as the schema expects.

Nothing is guessed or repaired: an unknown label, link type or property, a sentence id the page texts do not have, a
cell that is not a number, or a property written twice with two values is a problem (:attr:`Builder.problems`), and
:meth:`write` refuses while there is one, so whoever wrote the calls can fix them.
"""

from __future__ import annotations

import copy
import re
from pathlib import Path

from . import docmap, pgraph
from .curation_tools import CurationTools
from .util import load_doc, match_text

SID = re.compile(r"^S?\d+\.\d+$")
NUMBER = re.compile(r"^\s*([-+−–]?)\s*(\d+(?:\.\d+)?|\.\d+)\s*(?:(?:±|\+/-)\s*(\d+(?:\.\d+)?|\.\d+))?\s*$")
EV = "_evidence"               # a value's evidence until the value is placed on a record


class Builder:
    def __init__(self, folder: Path, repo: Path | None = None):
        self.tools = CurationTools(Path(folder), repo)
        self.folder = self.tools.folder
        sid = self.tools.info["source_id"]
        self.source = sid
        self.base = sid.replace("/source/", "/", 1) if "/source/" in sid else f"{sid}/records"
        doc = load_doc(self.tools.gpath)
        self.spec = pgraph.load_spec(pgraph.spec_for(self.tools.repo, doc["graph"].get("schema_version"), None, doc))
        self.existing = {r["id"] for r in doc["nodes"] + doc["links"]}
        self.labels = {n["id"]: n.get("label") for n in doc["nodes"]}       # of the records already in the graph
        nums = [int(m.group(1)) for r in doc["links"] for m in [re.search(r"/link/(\d+)$", r["id"])] if m]
        self.next_link = max(nums, default=0) + 1
        self.nodes: dict[str, dict] = {}
        self.links: list[dict] = []
        self.problems: list[str] = []
        self._map = None

    # ---------------------------------------------------------------- ids and schema
    def rid(self, local: str) -> str:
        """A short id (``catalyst/cu-zno``) in the source's namespace; an id with a prefix (``ex:...``) as it is."""
        local = str(local).strip()
        return local if ":" in local else f"{self.base}/{local.strip('/')}"

    def _declared(self, label: str | None = None, edge: str | None = None) -> dict:
        common = self.spec["common"]["link" if edge else "node"]["properties"]
        own = (self.spec["edges"].get(edge) if edge else self.spec["nodes"].get(label)) or {}
        return {**common, **(own.get("properties") or {})}

    def _problem(self, text: str) -> None:
        self.problems.append(text)

    # ---------------------------------------------------------------- evidence
    def _sentence(self, sid, around=None) -> dict | None:
        """One evidence item: a sentence id, or a list of consecutive ids of one page."""
        ids = [str(x).strip() for x in sid] if isinstance(sid, (list, tuple)) else str(sid).strip()
        bad = [x for x in (ids if isinstance(ids, list) else [ids]) if not SID.match(x)]
        if bad:
            self._problem(f"{bad[0]!r} is not a sentence id (<page>.<n>, as the page texts number them: 7.3, S2.4)")
            return None
        try:
            self.tools.index().span(ids)
        except ValueError as e:
            self._problem(str(e))
            return None
        sid = ids
        ev = {"sentence": sid, "kind": "text"}
        if around is not None:
            ev["around"] = str(around)
        return ev

    def _evidence(self, sids, around=None) -> list[dict]:
        return [e for e in (self._sentence(s, around) for s in sids) if e is not None]

    # ---------------------------------------------------------------- values
    def V(self, value, unit: str, *sids, **fields) -> dict:
        """A present value in the printed unit (``V(61, "%", "4.2")``); a range as ``V(None, "K", "3.1", lower=500,
        upper=550)``. Its evidence is quoted around the printed number (``as_reported`` when given)."""
        if value is None and not ("lower" in fields or "upper" in fields):
            self._problem(f"V(None, {unit!r}): a value needs a number, or lower and upper for a range")
        if isinstance(value, bool) or value is not None and not isinstance(value, (int, float)):
            self._problem(f"V({value!r}, {unit!r}): the value is not a number (T() writes a text value)")
        v = {"status": "present", **({"value": value} if value is not None else {}), "unit": unit,
             **{k: x for k, x in fields.items() if x is not None}}
        printed = fields.get("as_reported") or (value if value is not None else fields.get("lower"))
        v[EV] = self._evidence(sids, around=_printed(printed))
        return v

    def T(self, text: str, *sids, **fields) -> dict:
        """A text value (``T("rod-like", "3.4")``)."""
        return {"status": "present", "text_value": text, **fields, EV: self._evidence(sids)}

    def NR(self, reason: str = "not_stated_in_source", **fields) -> dict:
        """A value the source does not report (``NR(note="no loading is given")``)."""
        return {"status": "not_reported", "missing_reason": reason, **fields}

    def C(self, table: str, row: int, column, unit: str | None = None, **fields) -> dict:
        """The value of a table cell from the document map: ``row`` counts the data rows from 1 (the header is row
        0), ``column`` is an index or a word of one header. ``unit``: the printed unit (default: the one the header
        prints in parentheses, else ``not stated``)."""
        found = self._cell(table, row, column)
        if found is None:
            return {"status": "not_reported", "missing_reason": "not_extractable", EV: []}
        item, seg, cells, header, text, factor = found
        m = NUMBER.match(text.replace(",", ""))
        if not m:
            self._problem(f"C({table!r}, {row}, {column!r}): the cell {text!r} is not a number (write it with V or T "
                          "and the printed text as as_reported)")
            return {"status": "not_reported", "missing_reason": "not_extractable", EV: []}
        sign = -1 if m.group(1) in ("-", "−", "–") else 1
        num = sign * float(m.group(2))
        num = int(num) if num.is_integer() and "." not in m.group(2) else num
        v = {"status": "present", "value": num, "unit": unit or _header_unit(header) or "not stated"}
        if m.group(3):
            v["uncertainty"] = float(m.group(3))
        if factor:
            v["value"] = _scaled(num, factor)
            if "uncertainty" in v:
                v["uncertainty"] = _scaled(v["uncertainty"], factor)
            v["as_reported"] = text
            v["note"] = f"column header {header!r}: the printed cell x {factor:g}"
        elif text != str(num):
            v["as_reported"] = text
        v.update({k: x for k, x in fields.items() if x is not None})
        row_text = " ".join(c for c in cells if c)
        page = self.tools.index().pages.get(str(seg["page"]))
        ev = {"source": self.source, "kind": "table", "locator": f"p. {seg['page']}, {item.get('label') or table}"}
        if page and row_text and match_text(row_text) in match_text(" ".join(page)):
            ev["quote"] = row_text
        v[EV] = [ev]
        return v

    def _cell(self, table, row, column):
        if self._map is None:
            self._map = docmap.load(self.folder) or {}
        item = next((t for t in self._map.get("tables") or [] if t.get("key") == table), None)
        if item is None or not item.get("segments"):
            self._problem(f"C({table!r}, ...): the document map has no table {table!r} with cells "
                          f"(tables: {[t.get('key') for t in self._map.get('tables') or []]})")
            return None
        rows, header, segs = [], None, []
        for seg in item["segments"]:
            lines = (self.folder / seg["tsv"]).read_text(encoding="utf-8").splitlines()
            cells = [ln.split("\t") for ln in lines]
            if header is None:
                header = cells[0]
            rows += [(seg, r) for r in cells[1:]]
        if not 1 <= int(row) <= len(rows):
            self._problem(f"C({table!r}, {row}, ...): the table has data rows 1 to {len(rows)}")
            return None
        if isinstance(column, int):
            j = column
        else:
            hits = [k for k, h in enumerate(header) if str(column).lower() in h.lower()]
            if len(hits) != 1:
                self._problem(f"C({table!r}, {row}, {column!r}): {len(hits)} headers name {column!r} ({header})")
                return None
            j = hits[0]
        seg, cells = rows[int(row) - 1]
        if not 0 <= j < len(cells):
            self._problem(f"C({table!r}, {row}, {column!r}): the row has columns 0 to {len(cells) - 1}")
            return None
        factor = next((c["factor"] for s in item["segments"] for c in s.get("column_factors") or []
                       if c["column"] == j), None)
        return item, seg, cells, header[j] if j < len(header) else "", cells[j].strip(), factor

    # ---------------------------------------------------------------- records
    def _place(self, rid: str, props: dict) -> dict:
        """Move each value's evidence onto the record (ids e<n>) and name it on the value."""
        evidence = props.setdefault("evidence", [])
        taken = {e.get("id") for e in evidence if isinstance(e, dict) and e.get("id")}

        def next_id():
            k = len(taken) + 1
            while f"e{k}" in taken:
                k += 1
            taken.add(f"e{k}")
            return f"e{k}"

        for ev in evidence:                         # the record's own evidence first
            if isinstance(ev, dict) and not ev.get("id"):
                ev["id"] = next_id()

        def walk(x):
            if isinstance(x, dict):
                if EV in x:
                    ids = []
                    for ev in x.pop(EV):
                        ev = {**ev, "id": next_id()}
                        evidence.append(ev)
                        ids.append(ev["id"])
                    if ids:
                        x["evidence_ids"] = ids
                for k, y in x.items():
                    if k != "evidence":
                        walk(y)
            elif isinstance(x, list):
                for y in x:
                    walk(y)

        walk(props)
        if not evidence:
            props.pop("evidence")
        return props

    def _check_props(self, where: str, props: dict, declared: dict) -> None:
        for k in props:
            if k not in declared and k != "evidence":
                self._problem(f"{where}: property {k!r} is not declared (declared: {sorted(declared)[:40]})")

    def N(self, local_id: str, label: str, *sids, **props) -> str:
        """A record (``N("catalyst/cu-zno", "Catalyst", "3.2", name="Cu/ZnO")``): its own evidence is the cited
        sentences, quoted whole; its values carry theirs. Written again, new properties are added; a property
        given a second, different value is a problem."""
        rid = self.rid(local_id)
        if label not in self.spec["nodes"]:
            self._problem(f"N({local_id!r}): no label {label!r} in the schema")
            return rid
        props = copy.deepcopy(props)
        self._check_props(f"N({local_id!r})", props, self._declared(label=label))
        props["evidence"] = self._evidence(sids)
        props = self._place(rid, props)
        have = self.nodes.get(rid)
        if have is None:
            self.nodes[rid] = {"id": rid, "label": label, "props": props}
            return rid
        if have["label"] != label:
            self._problem(f"N({local_id!r}): written as {have['label']} and as {label}")
            return rid
        self._merge(rid, have["props"], props)
        return rid

    def _merge(self, rid, old: dict, new: dict) -> None:
        shift = len(old.get("evidence") or [])
        renamed = {}
        for i, ev in enumerate(new.get("evidence") or []):
            renamed[ev["id"]] = f"e{shift + i + 1}"
            old.setdefault("evidence", []).append({**ev, "id": renamed[ev["id"]]})

        def rename(x):
            if isinstance(x, dict):
                if "evidence_ids" in x:
                    x["evidence_ids"] = [renamed.get(i, i) for i in x["evidence_ids"]]
                for y in x.values():
                    rename(y)
            elif isinstance(x, list):
                for y in x:
                    rename(y)

        node = self.nodes.get(rid)
        declared = self._declared(label=node["label"]) if node else {}
        for k, v in new.items():
            if k == "evidence":
                continue
            rename(v)
            if k not in old:
                old[k] = v
            elif isinstance(old[k], list) and isinstance(v, list):
                old[k] += [x for x in v if x not in old[k]]
            elif (declared.get(k) or {}).get("type") == "map" and isinstance(old[k], dict) and isinstance(v, dict):
                for key, entry in v.items():                 # a map gains its new entries, one key at a time
                    if key not in old[k]:
                        old[k][key] = entry
                    elif old[k][key] != entry:
                        self._problem(f"{rid}: {k}.{key} written twice with two values")
            elif old[k] != v:
                self._problem(f"{rid}: {k} written twice with two values")

    def L(self, type: str, source: str, target: str, *sids, **props) -> str:
        """A link (``L("TESTS", test, catalyst, "4.1")``) from and to records by id (short or full)."""
        edge = self.spec["edges"].get(type)
        if edge is None:
            self._problem(f"L({type!r}, ...): no link type {type!r} in the schema")
        for end, rid, allowed in (("source", self.rid(source), (edge or {}).get("from")),
                                  ("target", self.rid(target), (edge or {}).get("to"))):
            label = (self.nodes.get(rid) or {}).get("label") or self.labels.get(rid)
            if label is None:
                self._problem(f"L({type!r}, ...): no record {rid} for its {end} (write it with N first)")
            elif allowed and label not in allowed:
                self._problem(f"L({type!r}, ...): its {end} is a {label}; {type} takes {allowed}")
        props = copy.deepcopy(props)
        self._check_props(f"L({type!r})", props, self._declared(edge=type))
        while f"{self.base}/link/{self.next_link}" in self.existing:
            self.next_link += 1
        lid = f"{self.base}/link/{self.next_link}"
        self.next_link += 1
        props["evidence"] = self._evidence(sids)
        self.links.append({"id": lid, "type": type, "source": self.rid(source), "target": self.rid(target),
                           "props": self._place(lid, props)})
        return lid

    def SET(self, record: str, prop: str, value, *sids) -> None:
        """Give a record written with :meth:`N` one more property (a value, a text, a list)."""
        rid = self.rid(record)
        n = self.nodes.get(rid)
        if n is None:
            self._problem(f"SET({record!r}, {prop!r}): no record {rid} written with N")
            return
        self._check_props(f"SET({record!r})", {prop: value}, self._declared(label=n["label"]))
        new = self._place(rid, {prop: copy.deepcopy(value), "evidence": self._evidence(sids)})
        self._merge(rid, n["props"], new)

    def ADD(self, record: str, prop: str, *values) -> None:
        """Append values to a list property of a record written with :meth:`N`."""
        rid = self.rid(record)
        n = self.nodes.get(rid)
        if n is None:
            self._problem(f"ADD({record!r}, {prop!r}): no record {rid} written with N")
            return
        d = self._declared(label=n["label"]).get(prop)
        if d is None or d.get("type") != "list":
            self._problem(f"ADD({record!r}, {prop!r}): {prop!r} is not a list property of {n['label']}")
            return
        self._merge(rid, n["props"], self._place(rid, {prop: list(copy.deepcopy(values)), "evidence": []}))

    # ---------------------------------------------------------------- the folder
    def records(self) -> tuple[list[dict], list[dict]]:
        return list(self.nodes.values()), list(self.links)

    def write(self) -> dict:
        """Write the records into the folder's graph (``CurationTools.upsert``: the quotes from the cited sentences);
        refused while :attr:`problems` lists one."""
        if self.problems:
            raise ValueError("nothing was written: " + "; ".join(self.problems))
        nodes, links = self.records()
        return self.tools.upsert(nodes, links)


def _printed(x) -> str | None:
    if x is None:
        return None
    if isinstance(x, float) and x.is_integer():
        return str(int(x)) if abs(x) < 1e15 else str(x)
    return str(x)


def _scaled(x: float, factor: float) -> float:
    return float(f"{x * factor:.12g}")


def _header_unit(header: str) -> str | None:
    """The unit a header prints in its last parentheses, without a power of ten ("i0 (×10⁻⁵ mA cm⁻²)" -> "mA cm⁻²")."""
    m = re.search(r"[(\[]([^()\[\]]*)[)\]]\s*$", header or "")
    if not m:
        return None
    unit = re.sub(r"^\s*(?:[×xX*·]\s*)?10\s*\^?\s*\(?\s*[-−–+]?\s*[\d⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]+\s*\)?\s*", "", m.group(1)).strip()
    return unit or None
