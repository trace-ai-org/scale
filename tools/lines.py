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
SIDS = re.compile(r"^(S?\d+)\.(\d+)(?:-(?:S?\d+\.)?(\d+))?$")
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
        elif c == "[":
            depth += 1
        elif c == "]":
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

    def __init__(self, builder: Builder):
        self.b = builder
        self.cur: list[tuple[str, tuple]] = []
        self.defaults: dict[str, str] = {}
        self.problems: list[str] = []
        self.ln = 0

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
            if not m:
                self.problem(f"evidence {t!r} is not a sentence id (4.2, S2.4, 4.2-4.4)")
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
        if head == "NR" or head.startswith("NR "):
            return self.b.NR(head[2:].strip() or "not_stated_in_source", **fields)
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
        printed = fields.get("as_reported")
        self.printed(printed if printed is not None else (num if z is None else _num(a)), ev)
        if z is not None and printed is None:
            self.printed(_num(z), ev)
        return self.b.V(num, unit, *ev, **{**add, **fields})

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
        if not seen:
            self.problem(f"{number} is not printed in sentence {shown}: cite the sentence that prints it, or give "
                         "the printed text as as=\"...\"")
        elif seen == contexts:
            self.problem(f"{number} is printed in sentence {shown} only as part of a date or a reference, not as "
                         "a value")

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
            out[k] = self.typed(v, (declared.get(k) or {}).get("type"), ev)
        return out

    def typed(self, v: str, kind: str | None, ev: list):
        if kind == "value":
            head, own, flds = self.head_ev(v, ev)
            return self.value(head, own, self.fields(flds, None, own))
        return self.literal(v)

    # ------------------------------------------------------------------ lines
    def line(self, raw: str) -> None:
        s = raw.strip()
        if not s or s.startswith("#"):
            return
        if s.startswith("."):
            return self.dot(s)
        if s[0] in "<>":
            return self.link_current(s)
        tok = s.split(None, 1)
        if tok[0] == "USE":
            self.cur = [x for p in split_top(tok[1] if len(tok) > 1 else "", ",") if p for x in expand(p)]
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
        return self.record(s)

    def record(self, s: str) -> None:
        head, ev, flds = self.head_ev(s, [])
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
        self.cur = expand(rid)
        for i, parts in self.cur:
            self.b.N(i, label, *ev, **self.fields(_sub(flds, parts), label, ev))

    def dot(self, s: str) -> None:
        m = re.match(r"^\.\s*([A-Za-z_]\w*)(?:\.([\w-]+)|\[([^\]]+)\])?\s*=\s*(.*)$", s)
        if not m:
            self.problem(f"not a property line, .<prop> = <value> [@ev]: {s[:60]!r}")
            return
        if not self.cur:
            self.problem("a property line before any record")
            return
        prop, key, vid, rest = m.groups()
        for rid, parts in self.cur:
            node = self.b.nodes.get(self.b.rid(rid))
            if node is None:
                self.problem(f".{prop}: {rid} was not written above (USE names records written in these lines)")
                continue
            d = self.b._declared(label=node["label"]).get(prop)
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
                v = self.value(head, ev, self.fields(flds, None, ev)) if item == "value" else self.literal(head)
                self.b.SET(rid, prop, {key: v}, *([] if item == "value" else ev))
            elif kind == "list":
                if item == "value":
                    extra = {"id": _sub(vid, parts)} if vid else {}
                    self.b.ADD(rid, prop, self.value(head, ev, {**self.fields(flds, None, ev), **extra}))
                else:
                    words = self.literal(head if head.startswith("[") else f"[{head}]")
                    self.b.ADD(rid, prop, *words)
            elif vid:
                self.problem(f".{prop}[{vid}]: {prop} is not a list property of {node['label']}")
            elif kind == "value":
                self.b.SET(rid, prop, self.value(head, ev, self.fields(flds, None, ev)))
            else:
                if flds:
                    self.problem(f".{prop}: a {kind or 'plain'} property takes no fields after '|'")
                self.b.SET(rid, prop, self.literal(head), *ev)

    def _link(self, typ: str, src: str, tgt: str, rest: str) -> None:
        head, ev, flds = self.head_ev(rest, [])
        if head:
            self.problem(f"{typ}: unexpected {head[:30]!r} after the link's ends")
        self.b.L(typ, src, tgt, *ev, **self.fields(flds, None, ev, edge=typ))

    def link_current(self, s: str) -> None:
        m = re.match(r"^([<>])\s*([A-Z][A-Z_]+)\s+(\S+)\s*(.*)$", s)
        if not m:
            self.problem(f"not a link line, > TYPE <target> [@ev]: {s[:60]!r}")
            return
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
        if not m:
            self.problem(f"not a link line, L TYPE <source> <target> [@ev]: {s[:60]!r}")
            return
        typ, a, z, rest = m.groups()
        for x, _ in expand(a):
            for y, _ in expand(z):
                self._link(typ, x, y, rest)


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


def compile_lines(builder: Builder, text: str) -> list[str]:
    """Compile ``text`` into calls on ``builder``. Returns every problem, each naming its line: the compiler's and
    the builder's (a builder problem is named by the line whose call made it)."""
    c = Lines(builder)
    for ln, raw in enumerate(text.splitlines(), 1):
        c.ln = ln
        before = len(builder.problems)
        c.line(raw)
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
