"""Repair the check errors of a curation folder that have one right fix: a fix of the record's shape, never of what
it says.

    python3 -I fixgraph.py <folder> [--scale CMD] [--rounds N] [--dry-run]

It runs `scale source check <folder>`, repairs the graph for the errors below, and checks again (up to ``--rounds``
times, default 3, while a round still repairs something). Every repair is printed and kept in
``work/fixgraph.json``, so the fix and the second reading see what changed. Nothing here reads the source or
changes a number, a unit or what a value refers to; an error it has no rule for stays for the curator.

- ``id 'x' names 2 values of the record (...)``: the later values get ``x_2``, ``x_3`` ...;
- ``a <TYPE> link joins a record to itself``: the link is dropped (it says nothing);
- ``<Label> fixes <prop> = 'a'; got 'b'``: the property becomes ``'a'``, which the label decides;
- an enum given as a value object (``{"status": "present", "text_value": "rod"}`` where ``rod`` is allowed): the
  word, when it is one the enum allows; a list item given so becomes its words when every word is allowed;
- ``expected an integer`` / ``expected a number``: a whole number, or a number written as text (``"12.5"``), or a
  value object holding one, becomes that number; anything else stays;
- ``missing_reason: '<text>' is not one of [...]`` on a ``not_reported`` value: ``not_stated_in_source``, the text
  kept in the value's note;
- ``<prop>[i]: expected an object`` for a bare word in a list of values: the word moves to the record's ``unmodeled``
  list (a node) or its ``note`` (a link);
- ``property 'p' is not declared for this type``: the content moves to the record's ``unmodeled`` list (a node).

Prints JSON: ``{"fixes": [...], "errors_before": n, "errors_after": n, "ok": bool}``; exits 0 when the check
passes afterwards, 1 when errors remain, 2 when the check could not run.
"""
import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

MISSING_DEFAULT = "not_stated_in_source"
STEP = re.compile(r"([\w-]+)|\[(\d+)\]")


# ---------------------------------------------------------------- locating a property by the check's pointer
def _steps(where):
    """'fraction.missing_reason' -> ['fraction', 'missing_reason']; 'facets[2]' -> ['facets', 2]."""
    out = []
    for m in STEP.finditer(where):
        out.append(int(m.group(2)) if m.group(2) is not None else m.group(1))
    return out


def _slot(props, where):
    """(container, key) of the property the check's pointer names, else (None, None). A step after a list may be a
    value's id ('result_values.j_co.unit'), as the check names list items by their id."""
    steps = _steps(where)
    cur = props
    for k, s in enumerate(steps):
        last = k == len(steps) - 1
        if isinstance(cur, list) and isinstance(s, str):
            s = next((i for i, x in enumerate(cur) if isinstance(x, dict) and x.get("id") == s), None)
            if s is None:
                return None, None
        if isinstance(cur, dict) and isinstance(s, str) and s in cur or \
                isinstance(cur, list) and isinstance(s, int) and 0 <= s < len(cur):
            if last:
                return cur, s
            cur = cur[s]
        else:
            return None, None
    return None, None


def _values(obj, path=""):
    """Every value object in a props tree with its dotted place (evidence and stewardship aside)."""
    if isinstance(obj, dict):
        if "status" in obj and path:
            yield path, obj
            return
        for k, x in obj.items():
            if k not in ("evidence", "stewardship"):
                yield from _values(x, f"{path}.{k}" if path else k)
    elif isinstance(obj, list):
        for i, x in enumerate(obj):
            yield from _values(x, f"{path}[{i}]")


def _number(x, whole):
    """The number a value object, a numeric string or a float holds (a whole one when ``whole``), else None."""
    if isinstance(x, dict):
        x = x.get("value")
    if isinstance(x, bool):
        return None
    if isinstance(x, str):
        t = x.strip().replace("−", "-")
        if not re.fullmatch(r"[-+]?(\d+(\.\d*)?|\.\d+)([eE][-+]?\d+)?", t):
            return None
        x = float(t)
    if not isinstance(x, (int, float)):
        return None
    if whole:
        return int(x) if float(x).is_integer() else None
    return x


def _word(w):
    return re.sub(r"[\s-]+", "_", str(w).strip(" '\"").lower())


# ---------------------------------------------------------------- the repairs
def repair(doc, errors):
    """Repair ``doc`` (a graph document, changed in place) for the check ``errors`` (``{record, message}``); return
    one line per repair."""
    nodes = {n.get("id"): n for n in doc.get("nodes", [])}
    links = {e.get("id"): e for e in doc.get("links", [])}
    fixes, drop = [], set()

    def log(rid, text):
        fixes.append(f"{rid}: {text}")

    for e in errors:
        rid, msg = e.get("record") or "", e.get("message") or ""
        rec = nodes.get(rid) or links.get(rid)
        if rec is None:
            continue
        props = rec.setdefault("props", {})

        m = re.match(r"^id '([^']+)' names \d+ values of the record \(", msg)
        if m:
            taken = {v.get("id") for _, v in _values(props)}
            seen = False
            for where, v in _values(props):
                if v.get("id") != m.group(1):
                    continue
                if seen:
                    k = 2
                    while f"{m.group(1)}_{k}" in taken:
                        k += 1
                    v["id"] = f"{m.group(1)}_{k}"
                    taken.add(v["id"])
                    log(rid, f"{where}: id {m.group(1)!r} -> {v['id']!r} (an id names one value)")
                seen = True
            continue

        if re.match(r"^an? \w+ link joins a record to itself$", msg) and rid in links:
            drop.add(rid)
            log(rid, f"{rec.get('type')} link from a record to itself dropped")
            continue

        m = re.match(r"^(\w+) fixes (\w+) = '([^']*)'; got ", msg)
        if m and rec.get("label") == m.group(1) and m.group(2) in props:
            old, props[m.group(2)] = props[m.group(2)], m.group(3)
            log(rid, f"{m.group(2)} {old!r} -> {m.group(3)!r} (fixed by {m.group(1)})")
            continue

        m = re.match(r"^([\w.\[\]-]+): (.*) is not one of \[(.*)\]$", msg)
        if m:
            allowed = re.findall(r"'([^']*)'", m.group(3))
            box, key = _slot(props, m.group(1))
            if box is None:
                continue
            x = box[key]
            if key == "missing_reason" and isinstance(box, dict) and box.get("status") == "not_reported":
                box["missing_reason"] = MISSING_DEFAULT
                box["note"] = "; ".join(([str(box["note"])] if box.get("note") else []) +
                                        [f"missing reason given as {x!r}"])
                log(rid, f"{m.group(1)} {x!r} -> {MISSING_DEFAULT!r} (the text kept in the note)")
            elif isinstance(x, dict):              # an enum given as a value object
                text = x.get("text_value") if isinstance(x.get("text_value"), str) else x.get("as_reported")
                words = [_word(w) for w in re.split(r"[,;/]|\band\b", str(text or "").strip(" []")) if w.strip()]
                if words and all(w in allowed for w in words):
                    if isinstance(box, list):
                        box[key:key + 1] = [w for w in dict.fromkeys(words) if w not in box]
                    elif len(words) == 1:
                        box[key] = words[0]
                    else:
                        continue
                    log(rid, f"{m.group(1)} value object -> {words if isinstance(box, list) else words[0]!r}")
            continue

        m = re.match(r"^([\w.\[\]-]+): expected (an integer|a number)$", msg)
        if m:
            box, key = _slot(props, m.group(1))
            if box is not None:
                n = _number(box[key], whole=m.group(2) == "an integer")
                if n is not None:
                    old, box[key] = box[key], n
                    log(rid, f"{m.group(1)} {json.dumps(old, ensure_ascii=False)[:60]} -> {n}")
            continue

        m = re.match(r"^(\w+)\[(\d+)\]: expected an object$", msg)
        if m and isinstance(props.get(m.group(1)), list) and int(m.group(2)) < len(props[m.group(1)]):
            lst, i = props[m.group(1)], int(m.group(2))
            if isinstance(lst[i], (str, int, float)) and not isinstance(lst[i], bool) and str(lst[i]).strip():
                word = lst.pop(i)
                kept = f"{m.group(1)}: {word}"
                if rid in nodes:
                    props.setdefault("unmodeled", []).append(kept)
                else:
                    props["note"] = "; ".join(([props["note"]] if props.get("note") else []) + [kept])
                log(rid, f"{m.group(1)}[{i}] {word!r} (not a value) -> {'unmodeled' if rid in nodes else 'note'}")
            continue

        m = re.match(r"^property '(\w+)' is not declared for this type$", msg)
        if m and rid in nodes and m.group(1) in props:
            x = props.pop(m.group(1))
            text = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)
            props.setdefault("unmodeled", []).append(f"{m.group(1)}: {text}")
            log(rid, f"{m.group(1)} (not declared for {rec.get('label')}) -> unmodeled")
            continue

    if drop:
        doc["links"] = [x for x in doc.get("links", []) if x.get("id") not in drop]
    return fixes


# ---------------------------------------------------------------- the folder
def check(folder, cmd):
    """`scale source check` of the folder: (its JSON report, or None when it could not run, and its message tail)."""
    r = subprocess.run([*shlex.split(cmd), "source", "check", str(folder)], capture_output=True, text=True)
    try:
        return json.loads(r.stdout), ""
    except ValueError:
        return None, (r.stderr or r.stdout)[-600:]


def graph_of(folder, report):
    name = report.get("graph") if report else None
    if name and (Path(folder) / name).is_file():
        return Path(folder) / name
    found = sorted(Path(folder).glob("*.graph.json"))
    return found[0] if len(found) == 1 else None


def run(folder, cmd, rounds=3, dry_run=False):
    folder = Path(folder)
    report, tail = check(folder, cmd)
    if report is None:
        return {"ok": False, "error": f"scale source check did not run: {tail}"}, 2
    before = len(report.get("errors") or [])
    path = graph_of(folder, report)
    fixes = []
    for _ in range(rounds):
        errors = report.get("errors") or []
        if not errors or path is None:
            break
        doc = json.loads(path.read_text(encoding="utf-8"))
        done = repair(doc, errors)
        if not done:
            break
        fixes += done
        if dry_run:
            break
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        report, tail = check(folder, cmd)
        if report is None:
            return {"ok": False, "fixes": fixes, "error": f"scale source check did not run: {tail}"}, 2
    after = len(report.get("errors") or [])
    out = {"fixes": fixes, "errors_before": before, "errors_after": before if dry_run else after,
           "ok": bool(report.get("ok")) and not dry_run}
    if fixes and not dry_run:
        log = folder / "work" / "fixgraph.json"
        log.parent.mkdir(parents=True, exist_ok=True)
        prior = json.loads(log.read_text(encoding="utf-8")) if log.is_file() else []
        log.write_text(json.dumps(prior + [{"fixes": fixes, "errors_before": before, "errors_after": after}],
                                  ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out, 0 if out["ok"] else 1


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("folder")
    p.add_argument("--scale", help='the scale command (default: $SCALE_CMD or "scale")')
    p.add_argument("--rounds", type=int, default=3)
    p.add_argument("--dry-run", action="store_true", help="print the repairs, write nothing")
    a = p.parse_args(argv)
    out, rc = run(a.folder, a.scale or os.environ.get("SCALE_CMD") or "scale", a.rounds, a.dry_run)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return rc


if __name__ == "__main__":
    sys.exit(main())
