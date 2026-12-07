#!/usr/bin/env python3
"""Expand compact value rows into a scale-catal fragment (the format merge.py and frag_check.py read).

    expand_rows.py <rows.txt> <source folder> [-o work/frags/<job>.json]

The model writes only what it decided (which record, which number, which uncertainty); this script writes the JSON:
defaults (status, qualifier, uncertainty kind/evaluation, evidence kind, reading, source), id prefixes, one evidence
item per panel and record with its transcription built from the rows, and gap files.

Rows file (one statement per line, `#` starts a comment, values with spaces in "quotes"):

    job fig5
    panel "p. 8, Fig. 5c" region=0.64,0.07,0.92,0.22 quote="The error bars correspond to the standard deviation" axes="y linear, ticks 0 and 100 %; x categories -0.2 ... -0.6 V"
    (a vector panel read with vec_fig.py: add reading=vector to the panel line; the evidence note then says so)
    defaults prop=faradaic_efficiency unit=% target=species/nh3 id=fe_nh3 errorbar=sd:3
    test/ca-cupd-m0p2  72.8  2.0  x="-0.2 V"
    test/ca-cupd-m0p3  72.2  2.1  x="-0.3 V"
    defaults prop=result_values var=var/j-geo unit=mA/cm2 id=j_t{x}min def="at t = {x} min" errorbar=
    test/ca-cupd-m0p2  -55  15  x=0  note="read after the initial spike"
    gap extraction_error test/lsv-cu about="Fig. 5a, Cu above 0 V" context="curves overlap at +0.2 and +0.1 V" consequence="points not recorded"
    json {"node": {...}}            # escape hatch: a raw new node, link or patch, passed through unchanged
    json {"link": {...}}
    json {"patch": {...}}

Row: `<record> <value> <uncertainty> [key=value ...]`; record ids are given without the source prefix. Row keys
override the defaults. Keys: prop (a list property: faradaic_efficiency, partial_current_density, result_values, or
any other list; `-` = figure evidence only, for a value the record already has: the reading goes into the evidence
transcription, no value is added), unit, target, unres (unresolved_target text), var (variable: a Variable record id, as in work/ids.txt), id (value id; may use {x} and other row
keys), def (definition; may use {x}), as (as_reported), note, x (the abscissa: used in templates and the transcription),
errorbar=sd:<n> (the uncertainty is the plotted error bar, SD of n measurements) or empty (a reading uncertainty).
`defaults` lines accumulate within a panel; a new `panel` resets them.
"""
import argparse
import hashlib
import json
import os
import re
import shlex
import sys

KNOWN = {"prop", "unit", "target", "unres", "var", "id", "def", "as", "note", "x", "errorbar"}


def kv(tokens):
    out = {}
    for t in tokens:
        k, sep, v = t.partition("=")
        if not sep:
            raise ValueError(f"expected key=value, got {t!r}")
        out[k] = v
    return out


def slug(s):
    return re.sub(r"[^a-z0-9]+", "", s.lower())[:24]


def ident(v):
    """'-0.2 V' -> 'm0p2v' (a value id is snake_case)."""
    s = str(v).strip().lower().replace("-", "m").replace("+", "p").replace(".", "p")
    return re.sub(r"[^a-z0-9_]", "", s)


def fmt(template, row, as_id=False):
    try:
        return template.format(**{k: ident(v) if as_id else v for k, v in row.items()})
    except KeyError as e:
        raise ValueError(f"template {template!r} needs {e} on the row")


def num(s):
    f = float(s)
    return int(f) if f.is_integer() and "." not in s and "e" not in s.lower() else f


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rows")
    ap.add_argument("folder")
    ap.add_argument("-o", "--out")
    a = ap.parse_args()
    folder = os.path.abspath(a.folder)
    brief = open(os.path.join(folder, "BRIEF.md")).read()
    prefix = re.search(r"Ids start `([^`]+)`", brief).group(1)
    source = re.search(r"the source is `([^`]+)`", brief).group(1)
    full = lambda rid: rid if rid.startswith("ex:") else prefix + rid

    job, panel, defaults, errors = None, None, {}, []
    patches, extra, gaps = {}, {"nodes": [], "links": [], "patches": []}, []
    ev_items = {}  # (panel locator, record) -> evidence item

    def patch(rec):
        return patches.setdefault(rec, {"node": rec, "evidence": [], "append": {}})

    for ln, line in enumerate(open(a.rows), 1):
        raw = line.strip()
        if not raw or raw.startswith("#"):
            continue
        try:
            if raw.startswith("json "):
                piece = json.loads(raw[5:])
                for k in ("node", "link", "patch"):
                    if k in piece:
                        extra[{"node":"nodes","link":"links","patch":"patches"}[k]].append(piece[k])
                continue
            tok = shlex.split(raw, comments=True)
            head = tok[0]
            if head == "job":
                job = tok[1]
            elif head == "panel":
                d = kv(tok[2:])
                panel = {"locator": tok[1], "region": [float(x) for x in d["region"].split(",")] if d.get("region") else None,
                         "quote": d.get("quote", ""), "axes": d.get("axes", ""), "vector": d.get("reading") == "vector"}
                if panel["vector"]:
                    panel["axes"] = ("values extracted from the PDF's vector paths with vec_fig.py (axes calibrated on "
                                     "the tick labels snapped to their tick marks) and confirmed on the overlay; "
                                     + panel["axes"])
                if not re.match(r"p\. S?\d+, ", panel["locator"]):
                    errors.append(f"line {ln}: the panel locator must start with the PDF page: \"p. 8, Fig. 5c\" or \"p. S38, Supplementary Fig. 28a\"")
                if not panel["quote"]:
                    errors.append(f"line {ln}: panel needs quote= (a short verbatim piece of the caption)")
                defaults = {}
            elif head == "defaults":
                for k, v in kv(tok[1:]).items():
                    if k not in KNOWN:
                        raise ValueError(f"unknown key {k}")
                    if v == "":
                        defaults.pop(k, None)
                    else:
                        defaults[k] = v
            elif head == "gap":
                gaps.append((tok[1], full(tok[2]), kv(tok[3:])))
            else:  # a value row
                if panel is None or job is None:
                    raise ValueError("value row before job/panel")
                rec, value, unc = full(tok[0]), tok[1], tok[2]
                row = {**defaults, **kv(tok[3:])}
                bad = set(row) - KNOWN
                if bad:
                    raise ValueError(f"unknown keys {sorted(bad)}")
                if "prop" not in row or "unit" not in row or ("id" not in row and row.get("prop") != "-"):
                    raise ValueError("prop, unit and id are needed (row or defaults)")
                key = (panel["locator"], rec)
                if key not in ev_items:
                    eid = f"{job}-{slug(panel['locator'].split(',')[-1])}-{slug(rec.rsplit('/', 1)[-1])}"
                    item = {"id": eid, "source": source, "locator": panel["locator"], "kind": "figure",
                            "reading": "vision", "transcription": "", "note": panel["axes"], "quote": panel["quote"]}
                    if panel["region"]:
                        item["region"] = panel["region"]
                    ev_items[key] = item
                    patch(rec)["evidence"].append(item)
                item = ev_items[key]
                if row["prop"] == "-":  # figure evidence for a value the text already gives: transcription only
                    shown = f"{value}" + (f" ± {unc}" if unc not in ("-", "") else "") + f" {row['unit']}"
                    what = row.get("id", "reading") + (f" at {row['x']}" if row.get("x") else "")
                    item["transcription"] = (item["transcription"] + "; " if item["transcription"] else "") + f"{what}: {shown}"
                    continue
                v = {"id": fmt(row["id"], row, as_id=True), "status": "present", "value": num(value), "unit": row["unit"],
                     "qualifier": "approximate", "evidence_ids": [item["id"]]}
                if unc not in ("-", ""):
                    v["uncertainty"] = num(unc)
                    if row.get("errorbar", "").startswith("sd:"):
                        v.update(uncertainty_kind="standard_deviation", uncertainty_evaluation="type_a",
                                 replicates=int(row["errorbar"][3:]))
                    else:
                        v.update(uncertainty_kind="standard_uncertainty", uncertainty_evaluation="type_b")
                for k, field in (("target", "target"), ("var", "variable")):
                    if row.get(k):
                        v[field] = full(row[k])
                if row.get("unres"):
                    v["unresolved_target"] = row["unres"]
                if row.get("def"):
                    v["definition"] = fmt(row["def"], row)
                if row.get("as"):
                    v["as_reported"] = row["as"]
                if row.get("note"):
                    v["note"] = row["note"]
                patch(rec)["append"].setdefault(row["prop"], []).append(v)
                what = v["id"] + (f" at {row['x']}" if row.get("x") else "")
                shown = f"{value}" + (f" ± {unc}" if unc not in ("-", "") else "") + f" {row['unit']}"
                item["transcription"] = (item["transcription"] + "; " if item["transcription"] else "") + f"{what}: {shown}"
        except Exception as e:  # report every bad line, then stop
            errors.append(f"line {ln}: {e}: {raw[:120]}")
    if job is None:
        errors.append("no job line")
    if errors:
        print(json.dumps({"ok": False, "errors": errors[:30]}))
        sys.exit(1)

    frag = {"job": job, "nodes": extra["nodes"], "links": extra["links"],
            "patches": list(patches.values()) + extra["patches"]}
    out = a.out or os.path.join(folder, "work", "frags", f"{job}.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump(frag, open(out, "w"), indent=1, ensure_ascii=False)
    gdir = os.path.join(folder, "work", "gaps")
    for kind, rec, d in gaps:
        gid = "GAP-" + hashlib.sha1(f"{job}|{rec}|{d.get('about', '')}".encode()).hexdigest()[:8].upper()
        about = d.get("about", "")
        g = {"id": gid, "kind": kind, "title": f"[{kind}] {about} ({rec})", "status": "open",
             "detected_by": "curate-corpus", "schema": "scale-catal 0.8.4", "records": [rec], "about": about,
             "source_context": d.get("context", ""),
             "evidence": [{"source": source, "locator": d.get("locator", panel["locator"] if panel else ""),
                           "kind": "figure", "quote": d.get("quote", panel["quote"] if panel else "")}],
             "consequence": d.get("consequence", ""), "candidate_mappings": [],
             "recommended_action": d.get("action", "Re-read the panel at higher resolution or ask the authors for the data."),
             "labels": ["curation", "figure"], "access": {"level": "public", "note": "open-access source"}}
        json.dump(g, open(os.path.join(gdir, gid + ".json"), "w"), indent=1)
    n = sum(len(x) for p in patches.values() for x in p["append"].values())
    print(json.dumps({"ok": True, "out": out, "values": n, "evidence_items": len(ev_items),
                      "raw_pieces": sum(len(x) for x in extra.values()), "gaps": len(gaps),
                      "rows_chars": len(open(a.rows).read()), "fragment_chars": len(json.dumps(frag))}))


if __name__ == "__main__":
    main()
