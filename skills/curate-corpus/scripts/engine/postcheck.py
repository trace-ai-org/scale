#!/usr/bin/env python3
"""Deterministic checks of a curated graph before the second reader (P5). Advisory: each finding says what to look at.

    postcheck.py <source folder> [--graph <graph.json>] [--doc-map <doc_map.json>] [--out <report.json>]

Checks
1. coverage: every figure and table of the document map (doc_map.py) has values citing it, or a gap that names it;
   the rest are listed (micrographs and spectra without numbers are legitimately empty: the reader decides).
2. text_vs_figure: a value backed by text and also by a figure reading whose transcription gives a different number
   for the same quantity (matched by the value id, or the target's formula/name, in the transcription).
3. ec_consistency: an electrochemical test whose partial current density for a product disagrees with its total
   current density x the product's Faradaic efficiency by more than 15 % (a sign of results paired from different
   runs, e.g. an LSV-derived partial current put on a chronoamperometry test).
4. duplicates: two values of one record with the same property, target, variable and definition but different
   numbers.
5. hygiene: a figure reading without uncertainty, region or transcription; an uncertainty of 0; a present product
   value of exactly 0 (an unreported product must be not_reported, never 0).
"""
import argparse
import collections
import json
import re
import statistics
from pathlib import Path

PANEL = re.compile(r"(Supplementary\s+|Supp\.?\s+)?(Fig(?:ure)?s?\.?|Table)\s*(S?)(\d+)\s*([a-z])?\b", re.I)
NUM = re.compile(r"[−-]?\d+(?:\.\d+)?")


def to_ma(v, unit):
    """A current (density) in mA (cm-2): A -> x1000, uA -> /1000; other units as they are."""
    u = str(unit or "").strip().lower().replace("µ", "u").replace("μ", "u")
    return v * 1000 if re.match(r"^a(\b|\s|/|$)", u) else (v / 1000 if re.match(r"^ua(\b|\s|/|$)", u) else v)


def fig_id(locator, si_page):
    m = PANEL.search(locator or "")
    if not m:
        return None
    kind = "tab" if m.group(2).lower().startswith("tab") else "fig"
    supp = "S" if (m.group(1) or m.group(3) or si_page) else ""
    return f"{kind}{supp}{m.group(4)}"


def is_si(locator):
    return bool(re.match(r"\s*p\.\s*S", locator or ""))


def values_of(node):
    """(property path, value object) for every present numeric value of a record."""
    out = []

    def walk(x, path):
        if isinstance(x, dict):
            if x.get("status") == "present" and isinstance(x.get("value"), (int, float)) \
                    and not isinstance(x.get("value"), bool):
                out.append((path, x))
            for k, v in x.items():
                if k != "evidence":
                    walk(v, f"{path}.{k}" if path else k)
        elif isinstance(x, list):
            for v in x:
                walk(v, path)

    walk({k: v for k, v in (node.get("props") or {}).items() if k != "evidence"}, "")
    return out


def nums(text):
    return [float(t.replace("−", "-")) for t in NUM.findall(text or "")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--graph")
    ap.add_argument("--doc-map")
    ap.add_argument("--out")
    a = ap.parse_args()
    folder = Path(a.folder)
    gpath = Path(a.graph) if a.graph else next(folder.glob("*.graph.json"))
    g = json.loads(gpath.read_text())
    dm_path = Path(a.doc_map) if a.doc_map else folder / "work" / "doc_map.json"
    dm = json.loads(dm_path.read_text()) if dm_path.exists() else None
    nodes = {n["id"]: n for n in g["nodes"]}
    short = lambda i: i.split("/", 2)[-1] if i.startswith("ex:") else i
    F = []

    def add(check, severity, record, msg):
        F.append({"check": check, "severity": severity, "record": short(record), "message": msg})

    # ---------------------------------------------------------------- 1 coverage
    cited_vals, cited_any = collections.Counter(), collections.Counter()
    for n in g["nodes"] + g["links"]:
        p = n.get("props") or {}
        ev = {e.get("id"): e for e in p.get("evidence") or [] if isinstance(e, dict)}
        for e in ev.values():
            fid = fig_id(e.get("locator"), is_si(e.get("locator")))
            if fid:
                cited_any[fid] += 1
        for _, v in values_of(n):
            for eid in v.get("evidence_ids") or []:
                e = ev.get(eid) or {}
                fid = fig_id(e.get("locator"), is_si(e.get("locator")))
                if fid:
                    cited_vals[fid] += 1
    cited_panels = collections.Counter()
    for n in g["nodes"] + g["links"]:
        p = n.get("props") or {}
        ev = {e.get("id"): e for e in p.get("evidence") or [] if isinstance(e, dict)}
        for _, v in values_of(n):
            for eid in v.get("evidence_ids") or []:
                loc = (ev.get(eid) or {}).get("locator", "")
                m = PANEL.search(loc)
                fid = fig_id(loc, is_si(loc))
                if m and fid:
                    letters = re.findall(r"\b([a-h])\b", loc[m.end() - 1:]) or ([m.group(5)] if m.group(5) else [])
                    for L in letters:
                        cited_panels[(fid, L.lower())] += 1
    gap_text = ""
    gdir = folder / "work" / "gaps"
    if gdir.is_dir():
        gap_text = " ".join(f.read_text(errors="ignore") for f in gdir.glob("*.json"))
    gap_ids = collections.Counter(fig_id(m.group(0), False) for m in PANEL.finditer(gap_text))
    gap_ids.update(fig_id(m.group(0), True) for m in re.finditer(r"p\. S\d+, (?:Supplementary\s+)?(?:Fig(?:ure)?\.?|Table)\s*S?\d+", gap_text))
    if dm:
        for item in dm["figures"] + dm["tables"]:
            fid = item["id"]
            if cited_vals[fid] or gap_ids[fid]:
                continue
            kind = item.get("kind", "table")
            sev = "major" if (kind in ("vector", "table") or fid.startswith(("fig", "tab")) and not fid[3:4] == "S") else "check"
            add("coverage", sev, fid, f"{item['id']} p. {item['page']} [{kind}] has no values citing it and no gap"
                + (f" (cited {cited_any[fid]} times as non-value evidence)" if cited_any[fid] else "")
                + f": {(item.get('caption') or '')[:110]}")

        for item in dm["figures"]:
            if item.get("kind") in ("vector", "mixed") and cited_vals[item["id"]] and item.get("panels"):
                miss = [p_["panel"] for p_ in item["panels"] if not cited_panels[(item["id"], p_["panel"])]
                        and not re.search(rf"{item['id'][3:]}\s*{p_['panel']}\b", gap_text)]
                if miss:
                    add("coverage", "check", item["id"], f"{item['id']} [{item['kind']}]: panels {', '.join(miss)} have no "
                        "values citing them and no gap (a scheme or image panel needs neither)")

    # ---------------------------------------------------------------- 2 text vs figure
    for n in g["nodes"]:
        p = n.get("props") or {}
        ev = {e.get("id"): e for e in p.get("evidence") or [] if isinstance(e, dict)}
        figs = [e for e in ev.values() if e.get("kind") == "figure" and e.get("transcription")]
        if not figs:
            continue
        for path, v in values_of(n):
            its = [ev.get(i) or {} for i in v.get("evidence_ids") or []]
            if not any(e.get("kind") == "text" for e in its):
                continue
            tgt = nodes.get(v.get("target") or "") or {}
            tokens = [v.get("id")]
            if tgt.get("label") == "ChemicalSpecies":   # a product: its formula or name marks its number
                tokens += [(tgt.get("props") or {}).get("formula"), (tgt.get("props") or {}).get("name")]
            tokens = [t for t in dict.fromkeys(tokens) if t and len(str(t)) > 1]
            for e in figs:
                tr = e["transcription"]
                ukey = re.sub(r"\s", "", str(v.get("unit", "")).lower())[:3]
                for tok in tokens:
                    pat = re.escape(str(tok)) + r"[^0-9−\-]{0,25}?([−-]?\d+(?:\.\d+)?)\s*([^\s,;)]{0,6})"
                    for m in re.finditer(pat, tr, re.I):
                        unit_after = re.sub(r"\s", "", m.group(2).lower())[:3]
                        if not ukey or not unit_after or not (unit_after.startswith(ukey[:2]) or ukey.startswith(unit_after[:2])):
                            continue
                        fv = float(m.group(1).replace("−", "-"))
                        tv = float(v["value"])
                        if abs(fv - tv) > max(0.05 * abs(tv), 2 * (v.get("uncertainty") or 0), 1e-9) and \
                                abs(fv - tv) > 0.5 * 10 ** (-len(str(tv).split(".")[-1]) if "." in str(tv) else 0):
                            add("text_vs_figure", "major", n["id"],
                                f"{path} {v.get('id')} = {tv} {v.get('unit')} (text) but {e.get('locator')} reads "
                                f"{fv} near {tok!r}: {tr[:120]}")
                        break

    # ---------------------------------------------------------------- 3 electrochemical consistency
    for n in g["nodes"]:
        if n["label"] != "CatalyticTest":
            continue
        p = n.get("props") or {}
        fe = {x.get("target"): x.get("value") for x in p.get("faradaic_efficiency") or []
              if isinstance(x, dict) and x.get("status") == "present"}
        totals = []
        cd = p.get("current_density")
        if isinstance(cd, dict) and cd.get("status") == "present":
            totals.append(to_ma(cd["value"], cd.get("unit")))
        for x in p.get("result_values") or []:
            var = str(x.get("variable") or "") + " " + str(x.get("id") or "")
            if x.get("status") == "present" and re.search(r"current|j[-_]", var) and "partial" not in var \
                    and not x.get("target") and str(x.get("unit", "")).lower().startswith("ma"):
                totals.append(to_ma(x["value"], x.get("unit")))
        if not totals:
            continue
        jt = statistics.median(totals)
        for x in p.get("partial_current_density") or []:
            if not (isinstance(x, dict) and x.get("status") == "present" and x.get("target") in fe):
                continue
            expect = abs(jt) * fe[x["target"]] / 100
            got = abs(to_ma(x["value"], x.get("unit")))
            if expect and abs(got - expect) / max(got, expect) > 0.15:
                add("ec_consistency", "major", n["id"],
                    f"partial current {x.get('id')} = {x['value']} but total {round(jt, 1)} x FE {fe[x['target']]} % "
                    f"= {round(expect, 1)} (median of {len(totals)} total-current values): paired from another run?")

    # ---------------------------------------------------------------- 4 duplicates, 5 hygiene
    for n in g["nodes"]:
        p = n.get("props") or {}
        ev = {e.get("id"): e for e in p.get("evidence") or [] if isinstance(e, dict)}
        seen = {}
        for path, v in values_of(n):
            key = (path, v.get("target"), v.get("variable"), v.get("definition"), v.get("unit"),
                   v.get("unresolved_target"), json.dumps(v.get("conditions"), sort_keys=True))
            if path.split(".")[0] in ("faradaic_efficiency", "partial_current_density") and v.get("target") \
                    and not v.get("definition"):
                if key in seen and abs(seen[key]["value"] - v["value"]) > 1e-9 and seen[key].get("id") != v.get("id"):
                    add("duplicates", "check", n["id"], f"{path} {seen[key].get('id')}={seen[key]['value']} and "
                        f"{v.get('id')}={v['value']}: same target/variable/definition, different numbers")
                seen.setdefault(key, v)
            its = [ev.get(i) or {} for i in v.get("evidence_ids") or []]
            figonly = its and all(e.get("kind") == "figure" for e in its)
            if figonly and v.get("uncertainty") is None:
                add("hygiene", "minor", n["id"], f"{path} {v.get('id')}: a figure reading without uncertainty")
            if figonly and any(not e.get("region") or not e.get("transcription") for e in its):
                add("hygiene", "minor", n["id"], f"{path} {v.get('id')}: figure evidence without region or transcription")
            if v.get("uncertainty") == 0:
                add("hygiene", "minor", n["id"], f"{path} {v.get('id')}: uncertainty 0 (never ± 0)")
            if v["value"] == 0 and path.split(".")[0] in ("faradaic_efficiency", "partial_current_density") :
                add("hygiene", "major", n["id"], f"{path} {v.get('id')}: a product value of exactly 0 (not_reported?)")

    order = {"major": 0, "check": 1, "minor": 2}
    F.sort(key=lambda f: (order[f["severity"]], f["check"], f["record"]))
    summary = collections.Counter((f["check"], f["severity"]) for f in F)
    res = {"graph": str(gpath), "findings": F,
           "summary": {f"{c}/{s}": k for (c, s), k in sorted(summary.items())}}
    if a.out:
        Path(a.out).write_text(json.dumps(res, indent=1, ensure_ascii=False))
    print(json.dumps(res["summary"]))
    for f in F[:40]:
        print(f"[{f['severity']}] {f['check']} {f['record']}: {f['message'][:230]}")
    if len(F) > 40:
        print(f"... {len(F) - 40} more")


if __name__ == "__main__":
    main()
