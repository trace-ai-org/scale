"""Section output as lines instead of Python: one statement per line, ids and numbers only, evidence a separate field.

    to_code(text, lists, labels) -> (python, notes)

Every input line becomes exactly one Python line (several statements joined with `; ` when an id expands), so a build
error at `echem.py:12` names DSL line 12 and the fix stage edits the DSL by line range. Grammar (fields separated by
` | `; `@` starts the evidence, which holds ONLY sentence ids like 7.3 / S2.4, table rows tab1:3 and a figure locator
fig5c; anything else there is dropped, never quoted):

  <id> <Label> [@ev] [| k=v; k=v]          a record; becomes the current record (ids may expand: test/ca-{cu,pd}-m0p{2,3})
  USE <id>[,<id>...]                       the current record(s) are made elsewhere (a bare `<id>` line too); `*` in an
                                           id matches the registry ids and the ids made above (USE test/ca-*)
  DEFAULT <Label> | k=v; k=v               properties every later record of that label gets (its own k=v win)
  .<prop> = <value> [@ev] [| fields]       a value on the current record(s)
  .<prop>.<key> = <value> ...              an entry of a map property (conditions, settings, properties, parameters)
  .<prop>[<value id>] = <value> ...        an entry of a list property (faradaic_efficiency, result_values)
  > <EDGE> <target> [@ev] [| k=v]          a link from the current record;  < <EDGE> <source> ...  a link to it
  L <EDGE> <source> <target> [@ev] [| k=v]
  HEADER | title=...; description=...
  GAP <kind> <id>[,<id>] [@ev] | about=<id>; context=...; consequence=...

  <value>: 12.5 mF cm-2 | -0.6..-1.0 V vs RHE (a range) | ~85 % | >12 h | "room temperature" (words) | NR [reason]
           | tab1:3:2 % (a table cell: table, row, column)
  In `.`, `>`, `<` lines `{1}`, `{2}` stand for the current id's 1st, 2nd expanded part.
  k=v values: bare words, "quoted text", [a, b] lists, numbers, or a value with a unit (pH=7.2 pH; flow_rate=3 mL/min).
"""
import re

SID = re.compile(r"^(?:S?\d+[A-Za-z]?|[A-Z]\d*)\.\d+$")
TABROW = re.compile(r"^(tab\w*?\d+):(\d+)(?::\d+)?$")       # a cell (tab1:4:5) is evidenced by its row
FIG = re.compile(r"^(?:fig|Fig\.?)\s*(S?\d+[a-z]?)$", re.I)
NUM = r"[−\-–+]?\d*\.?\d+(?:[eE][−\-+]?\d+)?"
VAL = re.compile(r"^(~|≈|>=|<=|>|<|≥|≤)?\s*(" + NUM + r")(?:\s*\.\.\s*(" + NUM + r"))?\s*(.*)$")
CELL = re.compile(r"^(tab\w*?\d+):(\d+):(\d+)\s*(.*)$")
ALIAS = {"as": "as_reported", "def": "definition", "var": "variable", "unc": "uncertainty", "n": "replicates",
         "kind": "uncertainty_kind", "q": "qualifier"}
MAPS = {"conditions", "settings", "parameters", "properties"}


def _f(x: str) -> float:
    x = x.replace("−", "-").replace("–", "-")
    v = float(x)
    return int(v) if re.fullmatch(r"[+-]?\d+", x) else v


def expand(pat: str) -> list:
    """Brace expansion with the chosen parts: [(id, (part1, part2, ...)), ...]."""
    m = re.search(r"\{([^{}]*)\}", pat)
    if not m:
        return [(pat, ())]
    body = m.group(1)
    r = re.fullmatch(r"(-?\d+)\.\.(-?\d+)", body)
    opts = [str(i) for i in range(int(r.group(1)), int(r.group(2)) + 1)] if r else [o.strip() for o in body.split(",")]
    out = []
    for o in opts:
        for rid, parts in expand(pat[:m.start()] + o + pat[m.end():]):
            out.append((rid, (o,) + parts))
    return out


def split_top(s: str, sep: str) -> list:
    """Split at sep outside quotes and brackets."""
    out, buf, q, depth = [], "", None, 0
    i = 0
    while i < len(s):
        c = s[i]
        if q:
            buf += c
            if c == q:
                q = None
        elif c in "\"'" and (not buf.strip() or buf.rstrip()[-1:] in "=[,(:"):
            q = c
            buf += c
        elif c in "[(":
            depth += 1
            buf += c
        elif c in "])":
            depth = max(0, depth - 1)
            buf += c
        elif depth == 0 and s.startswith(sep, i):
            out.append(buf)
            buf = ""
            i += len(sep)
            continue
        else:
            buf += c
        i += 1
    out.append(buf)
    return [x.strip() for x in out]


class Compiler:
    def __init__(self, lists=(), labels=(), values=(), known=(), plain=(), plain_lists=()):
        self.lists = set(lists)
        self.labels = set(labels)
        self.values = set(values)       # value-typed properties: words there are a text value, a bare number a value
        self.plain = set(plain) - self.values   # text/enum/string/number properties: a plain literal, not a value
        self.plain_lists = set(plain_lists)     # lists of words (particle_shape): a plain list, not value entries
        self.known = list(dict.fromkeys(known))
        self.defaults = {}
        self.cur = []          # [(id, parts)]
        self.notes = []

    # ------------------------------------------------------------------ pieces
    def ev(self, text: str, ln: int) -> list:
        """Evidence tokens -> Python expressions; only sentence ids, table rows and a figure locator are kept."""
        out, where = [], None
        for t in re.split(r"[\s,;]+", text.strip()):
            t = t.strip().strip("`'\"")
            if not t:
                continue
            if SID.match(t):
                out.append(repr(t))
            elif TABROW.match(t):
                m = TABROW.match(t)
                out.append(f"R({m.group(1)!r}, {int(m.group(2))})")
            elif FIG.match(t):
                where = "Fig. " + FIG.match(t).group(1)
            else:
                self.notes.append(f"line {ln}: evidence {t!r} is not a sentence id: dropped")
        if where and out and not out[0].startswith("R("):
            out[0] = f"E({out[0]}, where={where!r})"
        return out

    def lit(self, v: str):
        """A literal field value as Python source."""
        v = v.strip()
        if not v:
            return "''"
        if v[0] in "\"'" and v[-1] == v[0] and len(v) >= 2:
            return repr(v[1:-1])
        if v.startswith("[") and v.endswith("]"):
            return "[" + ", ".join(self.lit(x) for x in split_top(v[1:-1], ",") if x) + "]"
        if re.fullmatch(NUM, v):
            return repr(_f(v))
        if v in ("true", "True", "false", "False"):
            return "True" if v.lower() == "true" else "False"
        return repr(v)

    def fields(self, text: str, ln: int, ev=None, values=False) -> list:
        """`k=v; k=v` -> ["k=<py>", ...]; with values=True a value with a unit becomes V(...) on the line's evidence,
        `map.key=<value>` an entry of that map, and words or a bare number for a value-typed property a value."""
        out, maps = [], {}
        for part in split_top(text, ";"):
            if not part:
                continue
            if "=" not in part:
                self.notes.append(f"line {ln}: field {part[:30]!r} has no '=': dropped")
                continue
            k, v = part.split("=", 1)
            k = ALIAS.get(k.strip(), k.strip())
            mk = re.fullmatch(r"([A-Za-z_]\w*)\.([\w-]+)", k)
            if mk and values:                                 # properties.purity=99.9 %: a map entry
                maps.setdefault(mk.group(1), []).append(f"{mk.group(2)!r}: {self.value(v.strip(), ln, ev or [])}")
                continue
            if not re.fullmatch(r"[A-Za-z_]\w*", k):
                self.notes.append(f"line {ln}: field name {k[:30]!r}: dropped")
                continue
            v = v.strip()
            if values and "@" in v and not (VAL.match(v) and VAL.match(v).group(4).split("@")[0].strip()):
                # a literal with its own evidence (atmosphere="N2" @11.18): the evidence goes; words keep no quote
                v = re.sub(r"\s*@[\w.:\s,]*$", "", v).strip()
            if values and not (v[:1] in "\"'[") and (VAL.match(v) and VAL.match(v).group(4).split("@")[0].strip()
                                                     or v.startswith(("NR", "tab"))):
                out.append(f"{k}={self.value(v, ln, ev or [])}")
            elif values and k in self.values and v[:1] != "[":
                if re.fullmatch(NUM, v):                      # a bare number for a value property: a pure number
                    out.append(f"{k}={self.value(v + ' 1', ln, ev or [])}")
                else:                                         # words for a value property: a text value
                    w = v[1:-1] if v[:1] in "\"'" and v[-1:] == v[:1] else v
                    out.append(f"{k}=T({w!r}" + (", " + ", ".join(ev) if ev else "") + ")")
            else:
                out.append(f"{k}={self.lit(v)}")
        for m, entries in maps.items():
            out.append(f"{m}={{{', '.join(entries)}}}")
        return out

    def value(self, text: str, ln: int, ev_default: list, extra=()) -> str:
        """`<value> [@ev] [| fields]` -> V(...) / T(...) / NR(...) / C(...)."""
        parts = split_top(text, "|")
        head, flds = parts[0], " ; ".join(parts[1:])
        ev = ev_default
        if "@" in head:
            head, e = head.split("@", 1)
            ev = self.ev(e, ln) or ev_default
        head = head.strip()
        kw = self.fields(flds, ln) + list(extra)
        evs = ", ".join(ev)
        tail = (", " + evs if evs else "") + (", " + ", ".join(kw) if kw else "")
        if head[:1] in "\"'" and head[-1:] == head[:1]:
            return f"T({head[1:-1]!r}{tail})"
        if head.startswith("NR"):
            reason = head[2:].strip() or "not_stated_in_source"
            kw2 = [k for k in kw if k.split("=")[0] in ("id", "variable", "target")]
            return f"NR({reason!r}" + (", " + ", ".join(kw2) if kw2 else "") + ")"
        m = CELL.match(head)
        if m:
            return f"C({m.group(1)!r}, {int(m.group(2))}, {int(m.group(3))}, {m.group(4).strip()!r}" + \
                   (", " + ", ".join(kw) if kw else "") + ")"
        m = VAL.match(head)
        if not m:
            self.notes.append(f"line {ln}: value {head[:40]!r} is not a number with a unit: kept as words")
            return f"T({head!r}{tail})"
        sign, a, b, unit = m.groups()
        unit = unit.strip()
        add = []
        if b is not None:
            lo, hi = sorted((_f(a), _f(b)))
            add += [f"lower={lo!r}", f"upper={hi!r}"]
            num = lo
        else:
            num = _f(a)
        if sign in ("~", "≈"):
            add += ["qualifier='approximate'", f"as_reported={(sign + a + (' ' + unit if unit else '')).strip()!r}"]
        elif sign:
            add += [f"bound={'lower' if sign in ('>', '>=', '≥') else 'upper'!r}", f"as_reported={(sign + a).strip()!r}"]
        names = {k.split("=")[0] for k in kw}
        add = [x for x in add if x.split("=")[0] not in names]
        allkw = kw + add
        return f"V({num!r}, {unit!r}" + (", " + evs if evs else "") + (", " + ", ".join(allkw) if allkw else "") + ")"

    def sub(self, text: str, parts: tuple) -> str:
        return re.sub(r"\{(\d)\}", lambda m: parts[int(m.group(1)) - 1] if 0 < int(m.group(1)) <= len(parts) else m.group(0),
                      text)

    # ------------------------------------------------------------------ lines
    def line(self, raw: str, ln: int) -> str:
        s = raw.strip().strip("`")
        if not s or s.startswith("#"):
            return ""
        if s.startswith("."):
            return self.dot(s, ln)
        if s[0] in "<>":
            return self.link_cur(s, ln)
        tok = s.split(None, 1)
        if len(tok) == 2 and "/" in tok[0] and tok[1].lstrip()[:1] in ".<>":
            # `<id> .prop = value` / `<id> > EDGE target`: the id selects the record(s), the rest is that line
            self.cur = self.select(tok[0].split("@")[0])
            if not self.cur:
                self.notes.append(f"line {ln}: {tok[0][:40]!r} matches no record")
            return self.line(tok[1], ln)
        if tok[0] == "HEADER":
            rest = s[len("HEADER"):].lstrip(" |")
            return f"HEADER({', '.join(self.fields(rest, ln))})"
        if tok[0] == "USE" or (len(tok) == 1 or tok[1].startswith(("@", "|"))) and "/" in tok[0]:
            target = tok[1].split()[0] if tok[0] == "USE" and len(tok) > 1 else tok[0]
            self.cur = self.select(target.split("@")[0])
            if not self.cur:
                self.notes.append(f"line {ln}: USE {target[:40]!r} matches no record")
            return ""
        if tok[0] == "DEFAULT":
            # `DEFAULT <Label> [@ev] | k=v; ...`: evidence before the fields is dropped (each record line has its own)
            m = re.match(r"^DEFAULT\s+(\w+)\s*(?:@[^|]*)?\|?\s*(.*)$", s)
            if m:                                       # a later DEFAULT for the label adds to (and overrides) the earlier
                old = [x for x in split_top(self.defaults.get(m.group(1), ""), ";") if "=" in x]
                new = [x for x in split_top(m.group(2).strip(), ";") if "=" in x]
                keys = {x.split("=", 1)[0].strip() for x in new}
                self.defaults[m.group(1)] = " ; ".join([x for x in old if x.split("=", 1)[0].strip() not in keys] + new)
            return ""
        if tok[0] == "GAP":
            return self.gap(s, ln)
        if tok[0] == "L":
            return self.link_free(s, ln)
        return self.record(s, ln)

    def select(self, pat: str) -> list:
        """USE targets: comma-separated ids, each with brace expansion or `*` matching known ids (registry + made above)."""
        out = []
        for p in [x.strip() for x in split_top(pat, ",") if x.strip()]:
            if "*" in p:
                rx = re.compile("^" + re.escape(p).replace(r"\*", "[^ ]*") + "$")
                out += [(i, ()) for i in self.known if rx.match(i)]
            else:
                out += expand(p)
        return list(dict(out).items()) if out else []

    def record(self, s: str, ln: int) -> str:
        parts = split_top(s, "|")
        head, flds = parts[0], " ; ".join(parts[1:])
        ev = []
        if "@" in head:
            head, e = head.split("@", 1)
            ev = self.ev(e, ln)
        t = head.split()
        if len(t) < 2 or "/" not in t[0]:
            self.notes.append(f"line {ln}: not a record line ({s[:50]!r}): skipped")
            return ""
        rid, label = t[0], t[1]
        if not re.fullmatch(r"[A-Z]\w*", label):          # a record line names a Label (CatalyticTest), never `.prop`
            self.notes.append(f"line {ln}: {label[:30]!r} is not a record label: skipped")
            return ""
        self.cur = expand(rid)
        self.cur_ev = ev
        self.known += [i for i, _ in self.cur]
        if self.defaults.get(label):                        # DEFAULT properties first, the line's own win
            own = {x.split("=", 1)[0].strip() for x in split_top(flds, ";") if "=" in x}
            dflt = [x for x in split_top(self.defaults[label], ";") if "=" in x and x.split("=", 1)[0].strip() not in own]
            flds = " ; ".join(dflt + ([flds] if flds.strip() else []))
        out = []
        for i, p in self.cur:
            kw = self.fields(self.sub(flds, p), ln, ev, values=True)
            out.append(f"N({i!r}, {label!r}" + (", " + ", ".join(ev) if ev else "") + (", " + ", ".join(kw) if kw else "")
                       + ")")
        return "; ".join(out)

    def dot(self, s: str, ln: int) -> str:
        m = re.match(r"^\.\s*([A-Za-z_]\w*)(?:\s*\.\s*([\w-]+)|\s*\[([^\]]*)\])?\s*[=:]\s*(.*)$", s)
        if not m:
            self.notes.append(f"line {ln}: not a value line ({s[:50]!r}): skipped")
            return ""
        if not self.cur:
            self.notes.append(f"line {ln}: value line with no current record: skipped")
            return ""
        prop, key, vid, rest = m.groups()
        out = []
        for i, p in self.cur:
            r = self.sub(rest, p)
            if key:
                out.append(f"SET({i!r}, {prop!r}, {{{key!r}: {self.value(r, ln, getattr(self, 'cur_ev', []))}}})")
            elif vid is None and prop in self.plain_lists:  # .particle_shape = [plate, rod]: the words, added
                head = re.sub(r"\s+@\S.*$", "", split_top(r, "|")[0].strip())
                lit = self.lit(head if head.startswith("[") else f"[{head}]")
                words = lit[1:-1]                    # the list's items as Python source, one argument each
                out.append(f"ADD({i!r}, {prop!r}, {words})")
            elif vid is not None or prop in self.lists:
                extra = [f"id={self.sub(vid, p).strip()!r}"] if vid else []
                out.append(f"ADD({i!r}, {prop!r}, {self.value(r, ln, getattr(self, 'cur_ev', []), extra)})")
            elif prop in self.plain:                      # .technique = "ICP-MS" @13.39 -> 'ICP-MS' (no evidence on plain text)
                head = split_top(r, "|")[0]
                head = re.sub(r"\s+@\S.*$", "", head.strip()) if not head.strip()[:1] in "\"'" else \
                    re.sub(r"^((['\"]).*?\2)\s*@.*$", r"\1", head.strip())
                out.append(f"SET({i!r}, {prop!r}, {self.lit(head)})")
            else:
                out.append(f"SET({i!r}, {prop!r}, {self.value(r, ln, getattr(self, 'cur_ev', []))})")
        return "; ".join(out)

    def _link(self, typ, src, tgt, rest, ln):
        parts = split_top(rest, "|")
        head, flds = parts[0], " ; ".join(parts[1:])
        ev = self.ev(head.split("@", 1)[1], ln) if "@" in head else []
        kw = self.fields(flds, ln, ev, values=True)
        return f"L({typ!r}, {src!r}, {tgt!r}" + (", " + ", ".join(ev) if ev else "") + (", " + ", ".join(kw) if kw else "") + ")"

    def link_cur(self, s: str, ln: int) -> str:
        m = re.match(r"^([<>])\s*([A-Z][A-Z_]+)\s+(\S+)\s*(.*)$", s)
        if not m or not self.cur:
            self.notes.append(f"line {ln}: link line {'with no current record' if m else 'unreadable'}: skipped")
            return ""
        d, typ, other, rest = m.groups()
        out = []
        others = expand(other)
        # under brace-expanded records, a target expanded to as many parts pairs with them in order
        # (`test/lsv-{a,b}` then `> IN_ELECTROLYTE electrolyte/x-{a,b}`: a with a, b with b), never every pair
        paired = len(self.cur) > 1 and len(others) == len(self.cur) and "{" in other
        for k, (i, p) in enumerate(self.cur):
            for o, _ in ([others[k]] if paired else expand(self.sub(other, p))):
                src, tgt = (i, o) if d == ">" else (o, i)
                out.append(self._link(typ, src, tgt, self.sub(rest, p), ln))
        return "; ".join(out)

    def link_free(self, s: str, ln: int) -> str:
        m = re.match(r"^L\s+([A-Z][A-Z_]+)\s+(\S+)\s+(\S+)\s*(.*)$", s)
        if not m:
            self.notes.append(f"line {ln}: link line unreadable: skipped")
            return ""
        typ, a, b, rest = m.groups()
        return "; ".join(self._link(typ, x, y, rest, ln) for x, _ in expand(a) for y, _ in expand(b))

    def gap(self, s: str, ln: int) -> str:
        parts = split_top(s, "|")
        head, flds = parts[0], " ; ".join(parts[1:])
        ev = []
        if "@" in head:
            head, e = head.split("@", 1)
            ev = self.ev(e, ln)
        t = head.split()
        kind = t[1] if len(t) > 1 else "absent_source_information"
        ids = [x for y in t[2:] for x in y.split(",") if x]
        kw = self.fields(flds, ln)
        if not any(k.startswith("about=") for k in kw):
            kw.append("about=''")
        return f"GAP({kind!r}, {ids!r}" + (", " + ", ".join(ev) if ev else "") + ", " + ", ".join(kw) + ")"


def to_code(text: str, lists=(), labels=(), values=(), known=(), plain=(), plain_lists=()) -> tuple:
    c = Compiler(lists, labels, values, known, plain, plain_lists)
    out = []
    for ln, raw in enumerate(text.splitlines(), 1):
        try:
            out.append(c.line(raw, ln))
        except Exception as e:  # noqa: BLE001 - one unreadable line costs that line
            c.notes.append(f"line {ln}: {type(e).__name__}: {e}")
            out.append("")
    return "\n".join(out), c.notes
