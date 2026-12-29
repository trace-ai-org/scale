"""Curation as lines: one short statement per line, compiled into :class:`scale.build.Builder` calls.

    problems = compile_lines(builder, text)       # every problem names its line; nothing is written
    result = run(folder, text)                     # compile, then write when there is no problem

A model (or a person) writes ids, labels, numbers and sentence ids, never JSON or quotes; the builder checks the
schema and quotes the cited sentences. Nothing is repaired or guessed: a line that cannot be read, a field the
schema does not declare, a sentence id the page texts do not have, or a value whose number is not printed in the
sentence it cites is a problem for whoever wrote the line. Fields are separated by `` | ``; ``@`` starts the
evidence, sentence ids only (``@4.2``, ``@4.2,4.3``, ``@4.2-4.4`` for consecutive sentences of one page).

  <id> <Label> [@ev] [| k=v; k=v]       a record; it becomes the current record. ``{a,b}`` / ``{1..3}`` in an id
                                        writes one record per part, and ``{1}`` in the line's fields stands for the
                                        part (``test/run-{a,b} CatalyticTest | name="run {1}"``)
  USE <id>[,<id>]                       make records written above (or already in the graph) current again
  DEFAULT <Label> | k=v; k=v            fields every later record of that label gets; its own fields win
  .<prop> = <value> [@ev] [| k=v]       a property of the current record(s)
  .<map>.<key> = <value> ...            an entry of a map property (``.conditions.pressure = 50 bar @3.2``)
  .<list>[<id>] = <value> ...           an entry of a list property, with that value id
  > <TYPE> <target> [@ev] [| k=v]       a link from the current record; ``< <TYPE> <source>`` a link to it
  L <TYPE> <source> <target> [@ev] [| k=v]
  SERIES <fig><panel>:<series>[,<series>] -> <id>.<list> | variable=<id>; unit=<unit>; x="<what x is>";
         x_unit=<unit>; name="<what y is>" [; at=[x, ...]] [; k=v]
                                        every point read of those series, one value each, added to a list property
                                        (``result_values``) of the record: the reading's y in ``unit``, its x in the
                                        value's definition, the figure reading as evidence, an id made from the point
  # ...                                 a comment

  <value>:  12.5 mF cm-2 | 500..550 K (a range) | ~85 % | >12 h | "room temperature" (words) | NR [reason]
            | tab1:3:2 [unit] (a cell of the document map's table: table, data row from 1, column index or a
            header word)
  k=v:      a number, "quoted words", a bare word, [a, b] for a list; for a value-typed property a value as
            above, on the line's evidence. ``as="..."`` is the value as printed (as_reported).

Two checks guard against numbers that are printed but are not the value: a value whose number is not printed in
the sentences it cites, and one printed there only as part of a date ("September 10 to 14") or a reference
("vol. 20", "20 (1928)"), is a problem. A value printed differently from its number (a unit converted, "15,000")
names the printed text with ``as=``.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from .build import Builder
from .sentences import numbers

NUM = r"[−\-–+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][−\-+]?\d+)?"
VAL = re.compile(r"^(~|≈|>=|<=|>|<|≥|≤)?\s*(" + NUM + r")(?:\s*\.\.\s*(" + NUM + r"))?\s*(.*)$")
CELL = re.compile(r"^(tab\w*?\d+):(\d+):([^\s]+)\s*(.*)$")
FIGPOINT = re.compile(r"^[A-Za-z]+S?\d+(?:[a-z]\d*)?:s\d+\.[mbc]\d+(?:@[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)?$")
SIDS = re.compile(r"^(S?\d+)\.(\d+)(?:-(?:S?\d+\.)?(\d+))?$")
REFS = ("variable", "target", "produced_by", "normalized_by")
AUX = {"Variable", "ChemicalSpecies", "Instrument"}
ALIAS = {"as": "as_reported", "unc": "uncertainty", "n": "replicates", "q": "qualifier"}
MONTH = re.compile(r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\b", re.I)
REF_BEFORE = re.compile(r"(?:\bvol\.?|\bvolume|\bp\.|\bpp\.|\bno\.)\s*$", re.I)
REF_AFTER = re.compile(r"^\s*(?:,\s*\d+\s*)?\((?:1[89]|20)\d\d\)")


def _num(x: str):
    x = x.replace("−", "-").replace("–", "-")
    v = float(x)
    return int(v) if re.fullmatch(r"[+-]?\d+", x) else v


def expand(pat: str) -> list[tuple[str, tuple]]:
    """Brace expansion with the parts chosen: ``a-{x,y}`` -> [("a-x", ("x",)), ("a-y", ("y",))]."""
    m = re.search(r"\{([^{}]*)\}", pat)
    if not m:
        return [(pat, ())]
    r = re.fullmatch(r"(-?\d+)\.\.(-?\d+)", m.group(1))
    opts = [str(i) for i in range(int(r.group(1)), int(r.group(2)) + 1)] if r else \
        [o.strip() for o in m.group(1).split(",")]
    return [(rid, (o,) + parts) for o in opts for rid, parts in expand(pat[:m.start()] + o + pat[m.end():])]


def split_top(s: str, sep: str) -> list[str]:
    """Split at ``sep`` outside quotes and brackets."""
    out, buf, q, depth, i = [], "", None, 0, 0
    while i < len(s):
        c = s[i]
        if q:
            q = None if c == q else q
        elif c == '"':
            q = c
        elif c in "[{":
            depth += 1
        elif c in "]}":
            depth = max(0, depth - 1)
        elif depth == 0 and s.startswith(sep, i):
            out.append(buf.strip())
            buf, i = "", i + len(sep)
            continue
        buf += c
        i += 1
    out.append(buf.strip())
    return out


def _sub(text: str, parts: tuple) -> str:
    return re.sub(r"\{(\d)\}", lambda m: parts[int(m.group(1)) - 1] if 0 < int(m.group(1)) <= len(parts)
                  else m.group(0), text)


class Lines:
    """Compiles lines into calls on one :class:`Builder`; :attr:`problems` lists what could not be compiled."""

    def __init__(self, builder: Builder, figures: dict | None = None):
        self.b = builder
        self.figures = figures or {}            # readings of the folder's vector figures (scale.figurerows)
        self.cur: list[tuple[str, tuple]] = []
        self.back: list[tuple[str, tuple]] = []  # the records current before an inline Variable or species line
        self.defaults: dict[str, str] = {}
        self.problems: list[str] = []
        self.soft: list[str] = []                  # fields left out of a line that is kept
        self.ln = 0

    def known(self, local: str) -> str:
        """A record id as written, or the id of the record it names in other letter case (``char/FTIR`` for
        ``char/ftir``)."""
        full = self.b.rid(local)
        if full in self.b.nodes or full in self.b.labels:
            return local
        low = full.lower()
        hit = next((r for r in self.b.nodes if r.lower() == low), None)
        return hit or local

    def problem(self, text: str) -> None:
        self.problems.append(f"line {self.ln}: {text}")

    # ------------------------------------------------------------------ pieces
    def evidence(self, text: str) -> list:
        """``4.2,4.3`` -> ["4.2", "4.3"]; ``4.2-4.4`` -> [["4.2", "4.3", "4.4"]] (consecutive, one page)."""
        out = []
        for t in re.split(r"[\s,;]+", text.strip()):
            if not t:
                continue
            m = SIDS.match(t)
            if not m and FIGPOINT.match(t):
                out.append({"point": t})                  # a point of a figure read from its drawing
            elif not m:
                self.problem(f"evidence {t!r} is not a sentence id (4.2, S2.4, 4.2-4.4) or a figure point "
                             "(fig2b:s1.m3)")
            elif m.group(3) is None:
                out.append(t)
            else:
                a, z = int(m.group(2)), int(m.group(3))
                out.append([f"{m.group(1)}.{k}" for k in range(a, z + 1)] if z >= a else t)
        return out

    def literal(self, v: str):
        v = v.strip()
        if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
            return v[1:-1]
        if v.startswith("[") and v.endswith("]"):
            return [self.literal(x) for x in split_top(v[1:-1], ",") if x]
        if re.fullmatch(NUM, v):
            return _num(v)
        if v.lower() in ("true", "false"):
            return v.lower() == "true"
        return v

    def head_ev(self, text: str, ev_default: list) -> tuple[str, list, str]:
        """``<head> [@ev] [| fields]`` -> (head, evidence, fields); ``@`` inside "quoted words" is text."""
        parts = split_top(text, "|")
        fields = " ; ".join(p for p in parts[1:] if p)
        head, *ev = split_top(parts[0], "@")
        return head.strip(), (self.evidence(" ".join(ev)) if ev else ev_default), fields

    def value(self, head: str, ev: list, fields: dict):
        """A value: V, T, NR or C on the builder."""
        if len(head) >= 2 and head[0] == '"' and head[-1] == '"':
            return self.b.T(head[1:-1], *ev, **fields)
        for k in REFS:                                    # references on a value: full record ids
            if isinstance(fields.get(k), str) and "/" in fields[k] and ":" not in fields[k]:
                fields[k] = self.b.rid(self.known(fields[k]))
        if head == "NR" or head.startswith("NR "):
            fields.pop("reason", None)
            reason = head[2:].strip() or "not_stated_in_source"
            allowed = ((self.b.spec.get("value") or {}).get("fields") or {}).get("missing_reason", {}).get("values")
            if allowed and reason not in allowed:
                self.problem(f"NR {reason[:40]!r}: the reason is one of {allowed}; an explanation goes in note=\"...\"")
                return None
            return self.b.NR(reason, **fields)
        m = CELL.match(head)
        if m:
            col = int(m.group(3)) if m.group(3).isdigit() else m.group(3)
            return self.b.C(m.group(1), int(m.group(2)), col, m.group(4).strip() or None, **fields)
        m = VAL.match(head)
        if not m:
            self.problem(f"value {head[:40]!r} is not a number with a unit, \"words\", NR or a table cell")
            return None
        sign, a, z, unit = m.groups()
        unit = unit.strip()
        if unit in ("`", "-", "—", "''"):              # a mark for "no unit": a plain number
            unit = "1"
        if not unit:
            self.problem(f"value {head!r} has no unit (write 1 for a number without one)")
            return None
        add = {}
        if z is not None:
            lo, hi = sorted((_num(a), _num(z)))
            add.update(lower=lo, upper=hi)
            num = None
        else:
            num = _num(a)
        if sign in ("~", "≈"):
            add.update(qualifier="approximate")
        elif sign:
            add.update(bound="lower" if sign in (">", ">=", "≥") else "upper")
        points = [e for e in ev if isinstance(e, dict)]
        ev = [e for e in ev if not isinstance(e, dict)]
        for pt in points:                                # a value read from a figure: its number is the reading's
            got = self.figure_point(pt["point"], num)
            if got is None:
                return None
            ev.append(got["evidence"])
            add.setdefault("qualifier", "approximate")
            if got.get("u_y") is not None:
                add.update(uncertainty=got["u_y"], uncertainty_kind="standard_uncertainty",
                           uncertainty_evaluation="type_b")
        if "as_reported" in fields and not isinstance(fields["as_reported"], str):
            fields.pop("as_reported")                    # as= is the printed text; true/false or a number is not
        printed = fields.get("as_reported")
        sentences = [e for e in ev if not isinstance(e, dict)]
        self.printed(printed if printed is not None else (num if z is None else _num(a)), sentences)
        if z is not None and printed is None:
            self.printed(_num(z), sentences)
        ev = sentences + [e for e in ev if isinstance(e, dict)]
        return self.b.V(num, unit, *ev, **{**add, **fields})

    def figure_point(self, ref: str, number) -> dict | None:
        """The reading at a figure point; its y must be the value's number (within three standard uncertainties, or
        1 % when that is wider)."""
        from .figurerows import point
        from .util import ScaleError
        try:
            got = point(self.figures, ref)
        except ScaleError as e:
            self.problem(str(e))
            return None
        if number is None:
            self.problem(f"{ref}: a figure point gives one value, not a range")
            return None
        tol = max(3 * (got.get("u_y") or 0), 0.01 * abs(got["y"]), 1e-12)
        if abs(float(number) - got["y"]) > tol:
            self.problem(f"{number} is not the value read at {ref} (y = {got['y']:.4g}): write the value read there")
            return None
        return got

    def printed(self, number, ev: list) -> None:
        """A value's number must be printed in a sentence it cites, and not only as a date or a reference."""
        if not ev:
            return
        index = self.b.tools.index()
        if isinstance(number, str):                       # as printed: "15,000", "2.5 × 10⁻³"
            got = numbers(number)
            if not got:
                return
            wanted = got[0][2]
        else:
            wanted = {float(number)}
        seen = contexts = 0
        for sid in ev:
            try:
                _, text = index.span(sid)
            except ValueError:
                return                                    # the builder lists the bad id
            for a, z, vals in numbers(text):
                if any(_close(v, w) for v in vals for w in wanted):
                    seen += 1
                    contexts += _date_or_reference(text, a, z)
        shown = ev[0] if isinstance(ev[0], str) else f"{ev[0][0]}-{ev[0][-1]}"
        if not seen and isinstance(ev[0], str):           # cited one sentence off: the neighbour that prints it
            near = self._neighbour(ev[0], wanted)
            if near:
                ev[0] = near
                return
        if not seen:
            self.problem(f"{number} is not printed in sentence {shown}: cite the sentence that prints it, or give "
                         "the printed text as as=\"...\"")
        elif seen == contexts:
            self.problem(f"{number} is printed in sentence {shown} only as part of a date or a reference, not as "
                         "a value")

    def _neighbour(self, sid: str, wanted: set) -> str | None:
        """The one sentence within three of ``sid`` on its page that prints the number (not as a date or a
        reference), else None."""
        index = self.b.tools.index()
        m = SIDS.match(sid)
        if not m:
            return None
        try:
            ids = index.ids(m.group(1))
        except (KeyError, ValueError):
            return None
        if sid not in ids:
            return None
        k = ids.index(sid)
        hits = []
        for x in ids[max(0, k - 3):k + 4]:
            if x == sid:
                continue
            text = index.get(x)
            if any(any(_close(v, w) for v in vals for w in wanted) and not _date_or_reference(text, a, z)
                   for a, z, vals in numbers(text)):
                hits.append(x)
        return hits[0] if len(hits) == 1 else None

    def fields(self, text: str, label: str | None, ev: list, edge: str | None = None) -> dict:
        """``k=v; k=v`` -> properties; a value-typed property's text becomes a value on the line's evidence."""
        declared = self.b._declared(label=label, edge=edge) if (label or edge) else {}
        out: dict = {}
        for part in split_top(text, ";"):
            if not part:
                continue
            if "=" not in part:
                self.problem(f"field {part[:30]!r} has no '='")
                continue
            k, v = (x.strip() for x in part.split("=", 1))
            k = ALIAS.get(k, k)
            mk = re.fullmatch(r"([A-Za-z_]\w*)\.([\w-]+)", k)
            if mk:                                         # conditions.pressure=50 bar
                kind = (declared.get(mk.group(1)) or {}).get("items", {}).get("type")
                out.setdefault(mk.group(1), {})[mk.group(2)] = self.typed(v, kind, ev)
                continue
            if not re.fullmatch(r"[A-Za-z_]\w*", k):
                self.problem(f"field name {k[:30]!r} is not a property name")
                continue
            if (label or edge) and k not in declared:      # one field the label does not have: that field only
                self.soft.append(f"line {self.ln}: {k} is not a property of {label or edge}; left out")
                continue
            d = declared.get(k) or {}
            n0 = len(self.problems)
            got = self.typed(v, d.get("type"), ev, (d.get("items") or {}).get("type"))
            if (label or edge) and len(self.problems) > n0:  # a field that cannot be read: that field only
                self.soft += self.problems[n0:]
                del self.problems[n0:]
                continue
            out[k] = got
        return out

    def typed(self, v: str, kind: str | None, ev: list, item: str | None = None):
        if kind == "value":
            head, own, flds = self.head_ev(v, ev)
            return self.value(head, own, self.fields(flds, None, own))
        return self.plain(v, kind, item)

    def plain(self, v: str, kind: str | None, item: str | None = None):
        """A literal; a reference to a record (``of=test/t1``) as the record's full id; one word for a list property
        as a list of it."""
        x = self.literal(v)
        if kind == "ref" and isinstance(x, str):
            return self.b.rid(x)
        if kind == "list":
            x = x if isinstance(x, list) else [x]
            return [self.b.rid(y) if item == "ref" and isinstance(y, str) else y for y in x]
        return x

    # ------------------------------------------------------------------ lines
    def line(self, raw: str) -> None:
        s = raw.strip()
        if not s or s.startswith("#") or s.startswith("```"):
            return
        if s.startswith("."):
            return self.dot(s)
        if s[0] in "<>":
            return self.link_current(s)
        tok = s.split(None, 1)
        if tok[0] == "USE":
            self.cur = [(self.known(r), parts) for p in split_top(tok[1] if len(tok) > 1 else "", ",") if p
                        for r, parts in expand(p)]
            for rid, _ in self.cur:
                full = self.b.rid(rid)
                if full not in self.b.nodes and full not in self.b.labels:
                    self.problem(f"USE {rid}: no such record above or in the graph")
            return
        if tok[0] == "DEFAULT":
            m = re.match(r"^DEFAULT\s+(\w+)\s*\|\s*(.*)$", s)
            if not m:
                self.problem("DEFAULT <Label> | k=v; k=v")
                return
            self.defaults[m.group(1)] = " ; ".join(x for x in (self.defaults.get(m.group(1)), m.group(2)) if x)
            return
        if tok[0] == "L":
            return self.link_free(s)
        if tok[0] == "SERIES":
            return self.series(s)
        if tok[0] == "TABLE":
            return self.table(s)
        t2 = s.split()
        if len(t2) >= 3 and "/" in t2[0] and re.fullmatch(r"[A-Z][A-Z_]+", t2[1]) and t2[1] in self.b.spec["edges"]:
            return self.link_free(f"L {t2[1]} {t2[0]} " + s.split(None, 2)[2])   # a link written without its L
        if len(t2) >= 2 and "/" in t2[0] and t2[1].startswith("."):
            self.line("USE " + t2[0])                      # a property written after its record's id
            return self.dot(s.split(None, 1)[1])
        return self.record(s)

    def table(self, s: str) -> None:
        """``TABLE tab1:1..4 -> test/eis-{a,b,c,d}.result_values | 2=var/rct; 3=var/d0 cm2 s-1; 5=var/fe-co %
        target=species/co``: the cells of those rows and columns, one value each, on the row's record (the records
        expanded in row order, or one record for every row); the unit the header prints unless one is given."""
        from .build import NUMBER
        m = re.match(r"^TABLE\s+(tab\w*?\d+):([\d.,\s]+?)\s*->\s*(\S+?)\.([A-Za-z_]\w*)\s*(?:@[^|]*)?(?:\|\s*(.*))?$", s)
        if not m:
            self.problem("not a table line, TABLE tab1:<rows> -> <record>.<list> | <column>=<variable> [unit] "
                         f"[target=...]; ...: {s[:70]!r}")
            return
        tab, rows_s, rid, prop, cols_s = m.groups()
        rows: list[int] = []
        for part in re.split(r"\s*,\s*", rows_s.strip()):
            r = re.fullmatch(r"(\d+)\s*\.\.\s*(\d+)", part)
            rows += list(range(int(r.group(1)), int(r.group(2)) + 1)) if r else ([int(part)] if part.isdigit() else [])
        recs = [self.known(r) for r, _ in expand(rid)]
        if len(recs) not in (1, len(rows)):
            self.problem(f"TABLE {tab}: {len(rows)} rows but {len(recs)} records (one per row, or one for all)")
            return
        cols = []
        for part in split_top(cols_s or "", ";"):
            cm = re.match(r"^\s*(\d+)\s*=\s*(\S+)\s*(.*)$", part)
            if not cm:
                continue
            rest = cm.group(3)
            tm = re.search(r"\btarget\s*=\s*(\S+)", rest)
            unit = re.sub(r"\btarget\s*=\s*\S+", "", rest).strip().strip('"') or None
            cols.append((int(cm.group(1)), self.known(cm.group(2)), unit, self.known(tm.group(1)) if tm else None))
        if not cols:
            self.problem(f"TABLE {tab}: name the columns, <column>=<variable> [unit]")
            return
        made = 0
        for k, row in enumerate(rows):
            rec = recs[0] if len(recs) == 1 else recs[k]
            node = self.b.nodes.get(self.b.rid(rec))
            if node is None:
                self.problem(f"TABLE {tab}: {rec} was not written above")
                continue
            d = self.b._declared(label=node["label"]).get(prop) or {}
            if d.get("type") != "list" or (d.get("items") or {}).get("type") != "value":
                self.problem(f"TABLE {tab}: {prop} is not a list of values of {node['label']}")
                return
            have = {x.get("id") for x in node["props"].get(prop) or [] if isinstance(x, dict)}
            for col, var, unit, target in cols:
                n0 = len(self.b.problems)
                found = self.b._cell(tab, row, col)
                if found is None:
                    return                                 # the builder named the bad row or column
                _, _, cells, head, text, _ = found
                if not NUMBER.match(text.replace(",", "")):
                    del self.b.problems[n0:]
                    continue                               # a cell with no number: nothing to record
                vid = _snake(f"{tab}_r{row}_c{col}")
                if vid in have:
                    continue
                have.add(vid)
                label_cell = next((c for c in cells if c and not NUMBER.match(c.replace(",", ""))), "")
                fields = {"id": vid, "variable": self.b.rid(var),
                          "definition": f"{head.strip()} ({tab} row {row}"
                                        + (f": {label_cell}" if label_cell else "") + ")"}
                if target:
                    fields["target"] = self.b.rid(target)
                self.b.ADD(rec, prop, self.b.C(tab, row, col, unit, **fields))
                made += 1
        self.cur = [(r, ()) for r in dict.fromkeys(recs)]
        if not made:
            self.problem(f"TABLE {tab}: no numeric cell in those rows and columns")

    def series(self, s: str) -> None:
        """``SERIES fig2a:s1,s2 -> test/t1.result_values | variable=var/fe-co; unit=%; x="potential"; x_unit=V;
        name="CO faradaic efficiency"``: one value per point read (markers, bar ends; a curve at each ``at`` x)."""
        from .figurerows import point
        from .util import ScaleError
        m = re.match(r"^SERIES\s+([A-Za-z]+S?\d+(?:[a-z]\d*)?):(s\d+(?:\s*,\s*s\d+)*)\s*->\s*(\S+?)\.([A-Za-z_]\w*)\s*"
                     r"(?:@[^|]*)?(?:\|\s*(.*))?$", s)
        if not m:
            self.problem("not a series line, SERIES <fig><panel>:<series> -> <record>.<list> | variable=...; unit=...; "
                         f"x=\"...\"; x_unit=...; name=\"...\": {s[:70]!r}")
            return
        panel_key, series_ids, rid, prop, flds = m.groups()
        if "{" in rid:                                    # s1,s2 -> test/{a,b}: each series on its own record
            recs = [r for r, _ in expand(rid)]
            sers = [x.strip() for x in series_ids.split(",")]
            if len(recs) != len(sers):
                self.problem(f"SERIES {panel_key}: {len(sers)} series but {len(recs)} records (one record per series)")
                return
            for one, rec in zip(sers, recs):
                self.series(f"SERIES {panel_key}:{one} -> {rec}.{prop}" + (f" | {flds}" if flds else ""))
            self.cur = [(r, ()) for r in recs]
            return
        f: dict = {}
        flds = re.sub(r"(=\s*[\w./-]+)\s+(?=(?:target|unit|variable|x|x_unit|name|at)\s*=)", r"\1; ", flds or "")
        for part in split_top(flds, ";"):
            if "=" in part:
                k, v = (x.strip() for x in part.split("=", 1))
                f[ALIAS.get(k, k)] = v
        unit = (f.pop("unit", "") or "").strip().strip('"')
        var = (f.pop("variable", "") or "").strip()
        xname = str(self.literal(f.pop("x", '"x"')))
        xunit = str(self.literal(f.pop("x_unit", '""')) or "")
        name = str(self.literal(f.pop("name", '""')) or "")
        at = self.literal(f.pop("at", "[]"))
        at = at if isinstance(at, list) else [at]
        fig0, pnl0 = re.match(r"^([A-Za-z]+S?\d+)((?:[a-z]\d*)?)$", panel_key).groups()
        p0 = next((p for p in ((self.figures or {}).get(fig0) or {}).get("panels") or []
                   if p["panel"] == pnl0 and "read" in p), None)
        if not unit and p0:                               # the unit the axis prints: "FE (%)"
            ylab = str(((p0["read"].get("axes") or {}).get("y")) or "")
            mu = re.search(r"\(([^()]+)\)\s*$", ylab)
            unit = mu.group(1).strip() if mu else ""
        if not unit:
            self.problem(f"SERIES {panel_key}: unit=... is required (1 for a number without one)")
            return
        if not var:                                       # a Variable of its own, named by the series
            var = "var/" + (re.sub(r"[^a-z0-9]+", "-", (str(self.literal(f.get("name", '""'))) or panel_key)
                                   .lower()).strip("-")[:40] or panel_key.lower())
            if self.b.rid(var) not in self.b.nodes:
                self.b.N(var, "Variable", name=str(self.literal(f.get("name", '""'))) or var, scale="quantitative")
        rid = self.known(rid)
        var = self.known(var)
        full = self.b.rid(rid)
        node = self.b.nodes.get(full)
        if node is None:
            self.problem(f"SERIES {panel_key}: {rid} was not written above")
            return
        d = self.b._declared(label=node["label"]).get(prop) or {}
        if d.get("type") != "list" or (d.get("items") or {}).get("type") != "value":
            self.problem(f"SERIES {panel_key}: {prop} is not a list of values of {node['label']}")
            return
        vfull = self.b.rid(var)
        if vfull not in self.b.nodes and vfull not in self.b.labels:
            self.problem(f"SERIES {panel_key}: no Variable {var} above or in the graph")
            return
        extra = {k: self.literal(v) for k, v in f.items()}
        for k in REFS:
            if isinstance(extra.get(k), str) and "/" in extra[k] and ":" not in extra[k]:
                extra[k] = self.b.rid(extra[k])
        have = {x.get("id") for x in node["props"].get(prop) or [] if isinstance(x, dict)}
        fig, pnl = re.match(r"^([A-Za-z]+S?\d+)((?:[a-z]\d*)?)$", panel_key).groups()
        r = (self.figures or {}).get(fig) or {}
        panel = next((p for p in r.get("panels") or [] if p["panel"] == pnl and "read" in p), None)
        if panel is None:
            self.problem(f"SERIES {panel_key}: that panel was not read")
            return
        self.cur = expand(rid)
        made = 0
        for sid in [x.strip() for x in series_ids.split(",")]:
            ser = next((x for x in panel["read"]["series"] if x["id"] == sid), None)
            if ser is None:
                self.problem(f"SERIES {panel_key}: the panel has no series {sid}")
                continue
            refs = [p["id"] for p in ser.get("markers", [])] + [b["id"] for b in ser.get("bars", []) if "value" in b]
            refs += [f"{c['id']}@{x:g}" for c in ser.get("curves", []) for x in at if isinstance(x, (int, float))]
            for ref in refs:
                try:
                    got = point(self.figures, f"{panel_key}:{ref}")
                except ScaleError:
                    continue
                x = got["x"]
                xs = f"{x:.4g}" if isinstance(x, (int, float)) else str(x)
                vid = re.sub(r"[^a-z0-9]+", "_", f"{panel_key}_{ref}".lower()).strip("_")
                if vid in have:                           # the same series written twice
                    made += 1
                    continue
                have.add(vid)
                add = {"qualifier": "approximate", "id": vid, "variable": vfull,
                       "definition": f"{name or prop}, {xname} = {xs}{(' ' + xunit) if xunit else ''} ({panel_key})"}
                if got.get("u_y") is not None:
                    add.update(uncertainty=got["u_y"], uncertainty_kind="standard_uncertainty",
                               uncertainty_evaluation="type_b")
                y = got["y"]
                y = round(y, 4) if isinstance(y, float) else y
                self.b.ADD(rid, prop, self.b.V(y, unit, got["evidence"], **{**add, **extra}))
                made += 1
        if not made:
            self.problem(f"SERIES {panel_key}: no point was read in {series_ids}"
                         + (" (a curve needs at=[x, ...])" if not at else ""))

    def text_only(self, ev: list) -> list:
        """Evidence of a record, a link or a plain property: sentences only (a figure point is a value's)."""
        if any(isinstance(e, dict) for e in ev):
            self.problem("a figure point is evidence for a value only: cite a sentence here")
        return [e for e in ev if not isinstance(e, dict)]

    def record(self, s: str) -> None:
        head, ev, flds = self.head_ev(s, [])
        ev = self.text_only(ev)
        t = head.split()
        if len(t) != 2 or "/" not in t[0] or not re.fullmatch(r"[A-Z]\w*", t[1]):
            self.problem(f"not a record line, <kind>/<name> <Label> [@ev] [| fields]: {s[:60]!r}")
            return
        rid, label = t
        if label not in self.b.spec["nodes"]:
            self.problem(f"no label {label!r} in the schema")
            return
        own = {x.split("=", 1)[0].strip() for x in split_top(flds, ";") if "=" in x}
        dflt = [x for x in split_top(self.defaults.get(label, ""), ";")
                if "=" in x and x.split("=", 1)[0].strip() not in own]
        flds = " ; ".join(dflt + ([flds] if flds else []))
        if label in AUX and self.cur and all((self.b.nodes.get(self.b.rid(r)) or {}).get("label") not in AUX
                                             for r, _ in self.cur):
            self.back = self.cur
        elif label not in AUX:
            self.back = []
        self.cur = expand(rid)
        for i, parts in self.cur:
            got = self.fields(_sub(flds, parts), label, ev)
            old = (self.b.nodes.get(self.b.rid(i)) or {}).get("props") or {}
            got = {k: v for k, v in got.items() if k not in old or isinstance(v, list) or isinstance(old[k], dict)
                   and isinstance(v, dict) and "status" not in v}             # a record repeated: its first words win
            self.b.N(i, label, *ev, **got)

    def dot(self, s: str) -> None:
        m = re.match(r"^\.\s*([A-Za-z_]\w*)(?:\.([\w-]+)|\[([^\]]+)\])?\s*=\s*(.*)$", s)
        if not m:
            self.problem(f"not a property line, .<prop> = <value> [@ev]: {s[:60]!r}")
            return
        if not self.cur:
            self.problem("a property line before any record")
            return
        prop, key, vid, rest = m.groups()
        key = _snake(key) if key and key != "pH" and "{" not in key else key   # ids and keys are snake_case
        vid = _snake(vid) if vid and "{" not in vid else vid
        for rid, parts in self.cur:
            node = self.b.nodes.get(self.b.rid(rid))
            if node is None:
                self.problem(f".{prop}: {rid} was not written above (USE names records written in these lines)")
                continue
            d = self.b._declared(label=node["label"]).get(prop)
            if d is None and self.back:                   # after an inline Variable: the record it was written for
                alt = [(r, p) for r, p in self.back if (self.b._declared(
                    label=(self.b.nodes.get(self.b.rid(r)) or {}).get("label")).get(prop))]
                if alt:
                    self.cur = self.back
                    return self.dot(s)
            if d is None:
                self.problem(f".{prop}: not a property of {node['label']}")
                continue
            head, ev, flds = self.head_ev(_sub(rest, parts), [])
            kind = d.get("type")
            item = (d.get("items") or {}).get("type")
            if key:
                if kind != "map":
                    self.problem(f".{prop}.{key}: {prop} is not a map property of {node['label']}")
                    continue
                if key in (node["props"].get(prop) or {}):      # written already: the first value wins
                    self.soft.append(f"line {self.ln}: .{prop}.{key} of {rid} was given already; left out")
                    continue
                v = self.value(head, ev, self.fields(flds, None, ev)) if item == "value" else self.literal(head)
                self.b.SET(rid, prop, {key: v}, *([] if item == "value" else ev))
            elif kind == "list":
                if item == "value":
                    have = [x.get("id") for x in node["props"].get(prop) or [] if isinstance(x, dict)]
                    extra = {"id": _sub(vid, parts) if vid else f"{prop}_{len(have) + 1}"}
                    k = 2
                    while extra["id"] in have:                 # an id names one value of the record
                        extra["id"] = f"{_sub(vid, parts) if vid else prop}_{k}"
                        k += 1
                    self.b.ADD(rid, prop, self.value(head, ev, {**self.fields(flds, None, ev), **extra}))
                else:
                    words = self.plain(head if head.startswith("[") else f"[{head}]", "list", item)
                    self.b.ADD(rid, prop, *words)
            elif vid:
                self.problem(f".{prop}[{vid}]: {prop} is not a list property of {node['label']}")
            elif kind == "value":
                if prop in node["props"]:                       # written already: the first value wins
                    self.soft.append(f"line {self.ln}: .{prop} of {rid} was given already; left out")
                    continue
                self.b.SET(rid, prop, self.value(head, ev, self.fields(flds, None, ev)))
            else:
                if flds:
                    self.problem(f".{prop}: a {kind or 'plain'} property takes no fields after '|'")
                if prop in node["props"] and kind not in ("list", "map"):
                    continue                                  # written already: the first words win
                self.b.SET(rid, prop, self.plain(head, kind, item), *self.text_only(ev))

    def _link(self, typ: str, src: str, tgt: str, rest: str) -> None:
        head, ev, flds = self.head_ev(rest, [])
        ev = self.text_only(ev)
        if head:
            self.problem(f"{typ}: unexpected {head[:30]!r} after the link's ends")
        self.b.L(typ, self.known(src), self.known(tgt), *ev, **self.fields(flds, None, ev, edge=typ))

    def link_current(self, s: str) -> None:
        m = re.match(r"^([<>])\s*([A-Z][A-Z_]+)\s+(\S+)\s*(.*)$", s)
        if not m:
            self.problem(f"not a link line, > TYPE <target> [@ev]: {s[:60]!r}")
            return
        two = re.match(r"^(\S+/\S+)\s+(\S+/\S+)\s*(.*)$", f"{m.group(3)} {m.group(4)}")
        if two and m.group(1) == ">":                     # > TYPE <source> <target>: a link with both its ends
            return self.link_free(f"L {m.group(2)} {two.group(1)} {two.group(2)} {two.group(3)}")
        if not self.cur:
            self.problem("a link line before any record")
            return
        d, typ, other, rest = m.groups()
        others = expand(other)
        paired = len(self.cur) > 1 and len(others) == len(self.cur) and "{" in other   # a with a, b with b
        for k, (rid, parts) in enumerate(self.cur):
            for o, _ in ([others[k]] if paired else expand(_sub(other, parts))):
                self._link(typ, *((rid, o) if d == ">" else (o, rid)), _sub(rest, parts))

    def link_free(self, s: str) -> None:
        m = re.match(r"^L\s+([A-Z][A-Z_]+)\s+(\S+)\s+(\S+)\s*(.*)$", s)
        w = re.match(r"^L\s+(\S+/\S+)\s+([A-Z][A-Z_]+)\s+(\S+)\s*(.*)$", s)
        if not m and w and w.group(2) in self.b.spec["edges"]:   # L <source> TYPE <target>
            typ, a, z, rest = w.group(2), w.group(1), w.group(3), w.group(4)
            for x, _ in expand(a):
                for y, _ in expand(z):
                    self._link(typ, x, y, rest)
            return
        if not m:
            self.problem(f"not a link line, L TYPE <source> <target> [@ev]: {s[:60]!r}")
            return
        typ, a, z, rest = m.groups()
        for x, _ in expand(a):
            for y, _ in expand(z):
                self._link(typ, x, y, rest)


def _snake(x: str) -> str:
    """An id or a map key as snake_case: ``Fig2-s1-m1`` -> ``fig2_s1_m1``, ``2theta`` -> ``v_2theta``."""
    s = re.sub(r"[^a-z0-9]+", "_", x.strip().lower()).strip("_") or "v"
    return s if s[0].isalpha() else f"v_{s}"


def _close(a: float, b) -> bool:
    try:
        return abs(a - float(b)) <= 1e-9 * max(1.0, abs(a))
    except (TypeError, ValueError):
        return False


def _date_or_reference(text: str, a: int, z: int) -> bool:
    """A number printed as part of a date ("September 10 to 14", "10 Sept.") or a reference ("vol. 20",
    "20 (1928)", "20, 345 (1928)")."""
    before, after = text[max(0, a - 16):a], text[z:z + 24]
    if MONTH.search(before) or MONTH.match(after.lstrip()):
        return True
    return bool(REF_BEFORE.search(before) or REF_AFTER.match(after))


def compile_lines(builder: Builder, text: str, figures: dict | None = None) -> list[str]:
    """Compile ``text`` into calls on ``builder``. Returns every problem, each naming its line: the compiler's and
    the builder's (a builder problem is named by the line whose call made it). ``figures``: the folder's vector figure
    readings (:func:`scale.figurerows.read_figures`), for figure points as evidence."""
    c = Lines(builder, figures)
    for ln, raw in enumerate(text.splitlines(), 1):
        c.ln = ln
        before = len(builder.problems)
        try:
            c.line(raw)
        except Exception as e:                            # noqa: BLE001 - a line the builder cannot take
            c.problem(f"cannot be compiled: {type(e).__name__}: {str(e)[:120]}")
        c.problems += [f"line {ln}: {p}" for p in builder.problems[before:]]
    return c.problems


def run(folder: Path, text: str, repo: Path | None = None, write: bool = True) -> dict:
    """Compile the lines for one folder; write the records when there is no problem."""
    b = Builder(Path(folder), repo)
    problems = compile_lines(b, text)
    nodes, links = b.records()
    out = {"problems": problems, "records": len(nodes), "links": len(links), "written": False}
    if write and not problems:
        out["result"] = b.write()
        out["written"] = True
    return out


def main(argv: list[str] | None = None) -> int:
    """``python -m scale.lines <folder> <file.lines> [--dry-run]``: 0 written, 1 problems (listed), 2 usage."""
    args = list(sys.argv[1:] if argv is None else argv)
    dry = "--dry-run" in args
    args = [a for a in args if a != "--dry-run"]
    if len(args) != 2:
        print(main.__doc__, file=sys.stderr)
        return 2
    res = run(Path(args[0]), Path(args[1]).read_text(encoding="utf-8"), write=not dry)
    for p in res["problems"]:
        print(p)
    print(f"{res['records']} records, {res['links']} links; " + ("written" if res["written"] else "not written"))
    return 1 if res["problems"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
