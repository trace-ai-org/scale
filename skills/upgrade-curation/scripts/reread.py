#!/usr/bin/env python3
"""Re-read an upgraded curation for what the newer schema can hold, on a model behind an API (step 3 of the
upgrade-curation skill, automated): only the passages the worklist names, never whole papers.

    python3 reread.py <folder> --upgraded <upgraded graph> --report <upgrade-...json> --out <graph>
                      --api-base-url <url> --model <curator model> --checker <checker model>
                      [--api-key-name llm_api_key] [--api-key-env VAR] [--effort low] [--passes 2] [--parallel 4]
                      [--reuse-ops] [--no-triage] [--no-search-kinds]

<folder> holds the source's page texts (work/texts) and receives work/reread_ops.json, work/reread_log.json and
work/figure_candidates.json. The mechanical upgrade is done before:
`scale graph upgrade <graph> --to <version> --report-dir <folder> --enrich <Label.property> ... --write-to <upgraded>`.

1. Work items, from the report and the graph: each property the records could now hold (its contract and the
   records' pages), the records' `unmodeled` notes the new schema may now hold, Variables whose quantity_kind is
   missing or undeclared, and the pages that print a value of a newly declared kind (its words and units). Pages
   whose text is OCR noise are not read: their candidates, and figure and table captions that one model call
   picks as showing values of the added kinds, go to work/figure_candidates.json for a reader of the page images.
2. The curator model reads only those pages, a few items per call, in independent passes whose operations are
   united (`--passes`).
3. Code applies each operation: a value only with a quote found verbatim on its page (a close quote is repaired from
   the page's own text), never over an existing value, only in the scope the upgrade opened (its new properties;
   values of its new kinds in result_values); a unit that does not fit a dimensionless property, a stoichiometric
   ratio given as a utilization, and a unit with the prefix p (OCR reads the micro sign as p) are refused, the last
   sent to the page-image reader; every change is validated and undone if it fails.
4. The checker model is asked whether each new value is supported by its quote; a rejected value is undone.
5. The graph is written (REPORTED_IN derived) and validated; tokens, time and every refusal go to the log.

The key is the run's environment variable (--api-key-env) or its line in ~/.scale/sources/keys.txt
(--api-key-name), as for curate_run.py; it is never printed. The endpoint is OpenAI-compatible and asked for a
stream (some endpoints cap an unstreamed answer).
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "curate-corpus" / "scripts"))
import curate_run  # noqa: E402

API = {}        # base_url, key: set once in main()
REPO = Path(os.environ.get("SCALE_REPO") or Path(__file__).resolve().parents[3])   # the checkout whose schemas apply


def call(model, system, user, max_tokens=16000, extra=None):
    """One chat completion: (content, usage), streamed and retried by curate_run._chat."""
    t = time.time()
    sample = {"max_tokens": max_tokens, "temperature": 0, **(extra or {})}
    ans = curate_run._chat(API["base_url"], API["key"], model,
                           [{"role": "system", "content": system}, {"role": "user", "content": user}], sample=sample)
    usage = getattr(ans, "usage", None) or {}
    return ans[0], {"model": model, "seconds": round(time.time() - t, 1),
                    "prompt_tokens": usage.get("prompt_tokens", 0),
                    "completion_tokens": usage.get("completion_tokens", 0),
                    "reasoning_tokens": (usage.get("completion_tokens_details") or {}).get("reasoning_tokens", 0),
                    "finish": getattr(ans, "finish", None)}


def unit_refusal(contract, prop, unit, text):
    """Why a value's unit cannot be right, or None. `contract` is the property's contract text, `text` its quote and
    printed form. A dimensionless property (contract "[... [dimensionless]]") takes no unit but %, 1 or fraction; a
    utilization is never a stoichiometric ratio; the prefix p is how OCR often reads the micro sign (pF for µF), so
    such a value is read from the page image instead."""
    unit = (unit or "").strip()
    if "[dimensionless]" in (contract or "") and unit.lower() not in ("", "1", "%", "percent", "dimensionless", "fraction", "-"):
        return f"unit {unit!r} for a dimensionless property (e.g. a stoichiometric ratio is not a utilization)"
    if "utiliz" in str(prop or "").lower() and re.search(r"stoic", (text or "").lower()):
        return "a stoichiometric ratio is not a utilization (never computed from it)"
    if re.match(r"p(F|A|C|S|g|W|V|mol|L|m)\b", unit):
        return f"unit {unit!r}: the prefix p may be OCR for micro; sent to the page-image reader"
    return None


def parse_json(text):
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if m:
        t = m.group(1)
    i, j = t.find("{"), t.rfind("}")
    return json.loads(t[i:j + 1])


def page_of(loc, pages=None):
    """The text page a locator points to: "p. 5, Table 2" or "[page 5]" -> "5". With the page texts, a locator in
    the journal's own page numbers ("p. 2931, Table 1") goes to the page that prints that table or figure."""
    m = re.match(r"\s*(?:p+\.|\[?page)\s*(S?\d+)", loc or "", re.I)
    pg = m.group(1) if m else None
    if pages is None or pg in pages:
        return pg
    t = re.search(r"\b(Table|Fig(?:ure)?\.?|Scheme)\s*(S?\d+)", loc or "", re.I)
    if t:
        word = "Fig" if t.group(1).lower().startswith("fig") else t.group(1)
        pat = re.compile(rf"^\s*{word}\w*\.?\s*{t.group(2)}\b", re.I | re.M)
        on = [p for p, text in pages.items() if pat.search(text)]
        if on:
            return on[0]
    return pg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--upgraded", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--out", default="new.graph.json")
    ap.add_argument("--api-base-url", required=True, help="the OpenAI-compatible endpoint (…/v1)")
    ap.add_argument("--api-key-name", default="llm_api_key", help="its key's name in ~/.scale/sources/keys.txt")
    ap.add_argument("--api-key-env", default=None, help="or the environment variable that holds the key")
    ap.add_argument("--model", required=True, help="the curator model")
    ap.add_argument("--checker", required=True, help="the model that checks each new value against its quote")
    ap.add_argument("--effort", default="low",
                    help="the curator's reasoning effort (sent as chat_template_kwargs.reasoning_effort): low | medium | high")
    ap.add_argument("--chunk", type=int, default=4, help="work items per call")
    ap.add_argument("--passes", type=int, default=2, help="curator passes; their operations are united (then checked)")
    ap.add_argument("--pass2", choices=["additions", "all", "empty"], default="all",
                    help="pass 2: every chunk told what pass 1 found, asked for additions (default); 'all' = an "
                         "independent full pass; 'empty' = only chunks whose pass 1 found nothing")
    ap.add_argument("--reuse-ops", action="store_true", help="apply the operations saved by the last run (no model calls)")
    ap.add_argument("--no-triage", dest="triage", action="store_false", help="no caption triage call")
    ap.add_argument("--no-search-kinds", dest="search_kinds", action="store_false",
                    help="do not search the pages for values of the newly declared kinds")
    ap.add_argument("--parallel", type=int, default=4, help="calls at once (an endpoint may cap concurrent sessions per key)")
    a = ap.parse_args()
    folder = Path(a.folder).resolve()
    import warnings
    warnings.filterwarnings("ignore")
    from scale import pgraph, rights
    from scale.util import match_text
    API["base_url"] = a.api_base_url
    API["key"] = curate_run._api_key({"key_name": a.api_key_name, "key_env": a.api_key_env}) or ""
    if not API["key"] and not os.environ.get("REREAD_DRY") and not a.reuse_ops:
        sys.exit(f"no key: add `{a.api_key_name}: <key>` to ~/.scale/sources/keys.txt or set --api-key-env")

    doc = json.loads((folder / a.upgraded).read_text())
    rep = json.loads((folder / a.report).read_text())
    version = doc["graph"]["schema_version"]
    spec = pgraph.load_spec(pgraph.spec_for(REPO, version, None, doc))
    texts = rights.read_texts(folder / "work" / "texts", None, doc)
    src = next(iter(texts))
    parts = re.split(r"^\[page ([^\]]+)\]\s*$", texts[src], flags=re.M)
    pages = {parts[i]: parts[i + 1] for i in range(1, len(parts) - 1, 2)}
    dom = (doc["graph"].get("follows_domains") or ["catalysis"])[0]
    desc = json.loads(subprocess.run([sys.executable, "-m", "scale.cli", "graph", "describe", "--domain", dom],
                                     capture_output=True, text=True, check=True).stdout)
    kinds = desc["quantity_kinds"]
    nodes = {n["id"]: n for n in doc["nodes"]}
    short = lambda rid: rid.rsplit("/", 2)[-2] + "/" + rid.rsplit("/", 1)[-1] if rid.count("/") >= 2 else rid

    # ---------------------------------------------------------------- 1 work items
    items, cite_pages, contracts, prop_groups = [], set(), {}, {}
    triage_calls = []
    for it in rep.get("worklist", {}).get("items", []):
        n = nodes.get(it["record"])
        if not n:
            continue
        for p in it.get("could_add", []) + [x for x in it.get("asks", []) if isinstance(x, str)]:
            L = desc["labels"].get(n["label"], {})
            contracts[f"{n['label']}.{p}"] = str((L.get("properties") or {}).get(p, ""))[:700]
        pg_ = {page_of(l, pages) for l in it.get("locators", [])}
        for p in it.get("could_add", []) + [x for x in it.get("asks", []) if isinstance(x, str)]:
            g_ = prop_groups.setdefault(p, {"records": [], "pages": set()})
            g_["records"].append(it["record"])
            g_["pages"] |= pg_
        cite_pages |= pg_
    added = set()
    for st in rep.get("steps", []):
        for np_ in st.get("new_properties", []):
            added.add(np_["property"])
        for ch in st.get("value_and_evidence", []):
            m = re.match(r"quantities\.kinds\.(\w+)", ch.get("change", ""))
            if m:
                added.add(m.group(1))
    new_props = {np_["property"] for st in rep.get("steps", []) for np_ in st.get("new_properties", [])}
    LIST_PROPS = {"result_values", "parameters"}
    phrases = {x.replace("_", " ") for x in added}
    stems = {w[:7] for x in added for w in x.split("_") if len(w) >= 6}
    def relevant(note):
        t = note.lower()
        return any(p in t for p in phrases) or any(s in t for s in stems)
    for n in doc["nodes"]:
        um = [u for u in (n.get("props") or {}).get("unmodeled") or [] if relevant(u)]
        if um:
            pg_ = {page_of(e.get("locator"), pages) for e in (n.get("props") or {}).get("evidence") or []}
            items.append({"record": n["id"], "label": n["label"], "unmodeled_notes": um, "_pages": pg_})
            cite_pages |= pg_
        if n["label"] == "Variable":
            k = (n.get("props") or {}).get("quantity_kind")
            if not k or k not in kinds:
                pg_ = {page_of(e.get("locator"), pages) for e in (n.get("props") or {}).get("evidence") or []}
                items.append({"record": n["id"], "label": "Variable", "quantity_kind_now": k,
                              "task": "give a declared quantity_kind", "_pages": pg_})
                cite_pages |= pg_
    # pages that print a value of a kind the steps added (code search: the kind's words and its example units)
    figure_candidates, log_search = [], {}
    if a.search_kinds:
        def norm(t):
            t = t.lower().replace("μ", "u").replace("µ", "u").replace("−", "-").replace("–", "-").replace("ω", "ohm")
            return re.sub(r"\s+", "", t)
        new_kinds = sorted(k for k in added if k in kinds)
        terms = {}
        for k in new_kinds:
            words = {k.replace("_", " ")} | {w for w in k.split("_") if len(w) >= 7}
            # the specific phrases the kind's description names ("CO-stripping charge", "hydrogen-underpotential-deposition")
            dsc = ((spec["quantities"].get("kinds") or {}).get(k) or {}).get("description", "").lower()
            words |= {w.replace("-", " ") for w in re.findall(r"[a-z]+(?:-[a-z]+)+", dsc) if len(w) >= 8}
            units = {u.strip() for u in re.findall(r"\(([^()]{1,14})\)", ((spec["quantities"].get("kinds") or {}).get(k) or {}).get("description", ""))
                     if re.search(r"[a-zA-Zµμ]", u) and not re.search(r"\b(the|a|as|or|and|of)\b", u)}
            units = {x for u in units for x in re.split(r",\s*", u) if len(norm(x)) >= 2}
            terms[k] = ({w.lower() for w in words}, {norm(u) for u in units})
        hits, unit_hits = {}, {}
        for p, txt in pages.items():
            low, nt = txt.lower().replace("-", " "), norm(txt)
            for k, (ws, us) in terms.items():
                u_hit = any(u in nt for u in us if len(u) >= 3)
                if any(w in low for w in ws) or u_hit:
                    hits.setdefault(k, set()).add(p)
                if u_hit:
                    unit_hits.setdefault(k, set()).add(p)
        for k in list(hits):
            if len(hits[k]) > max(2, 0.5 * len(pages)):  # the words are too common to point anywhere:
                if unit_hits.get(k):                      # keep the pages that print one of the kind's units
                    hits[k] = unit_hits[k]
                else:
                    hits.pop(k)
        for k, ps in hits.items():
            log_search[k] = sorted(ps)
            for p in ps:
                holds_rv = {L for L, d_ in desc["labels"].items() if "result_values" in (d_.get("properties") or {})}
                cand = [n["id"] for n in doc["nodes"] if n["label"] in holds_rv
                        and any(page_of(e.get("locator"), pages) == p for e in (n.get("props") or {}).get("evidence") or [])][:12]
                items.append({"record": f"page:{p}", "label": "page", "find_values_of_kinds": [k],
                              "candidate_records": cand, "_pages": {p}})

        # figure captions: specific phrases only (multi-word names, description phrases, long words), on every page:
        # a kind common in this paper is exactly what its figures may plot
        for k, (ws, us) in terms.items():
            spec_words = {w for w in ws if " " in w or len(w) >= 9}
            if not spec_words:
                continue
            for p, txt in pages.items():
                for ln in txt.splitlines():
                    l2 = ln.lower().replace("-", " ")
                    if re.match(r"\s*(fig\.?|figure)\s*\d+", l2) and any(w in l2 for w in spec_words):
                        figure_candidates.append({"page": p, "kind": k, "caption": ln.strip()[:200]})
        (folder / "work" / "figure_candidates.json").write_text(json.dumps(figure_candidates, indent=1))

    def garble(text):
        ls = [l for l in text.splitlines() if len(l.strip()) >= 3]
        bad = sum(1 for l in ls if sum(c.isalnum() for c in l) < 0.5 * len(l.strip()) or re.search(r"[©•»«■]", l))
        return bad / max(len(ls), 1)
    garbled = {p for p, t in pages.items() if garble(t) > 0.3}
    # values of new kinds on garbled pages: read from the image (figure step), not from OCR noise
    if a.search_kinds:   # garbled pages: OCR splits and misspells words, so match 8-letter stems with spaces removed
        for k, (ws, us) in terms.items():
            stems_ = {re.sub(r"\s+", "", w)[:8] for w in ws if len(re.sub(r"\s+", "", w)) >= 8}
            for p in garbled:
                flat = re.sub(r"\s+", "", pages[p].lower())
                if stems_ and any(st_ in flat for st_ in stems_):
                    log_search.setdefault(k, [])
                    if p not in log_search[k]:
                        log_search[k] = sorted(set(log_search[k]) | {p})
    for k, ps in (log_search or {}).items():
        for p in sorted(set(ps) & garbled):
            figure_candidates.append({"page": p, "kind": k, "caption": f"page {p}: a table or text the page text garbles (OCR noise); read it from the page image"})
    # caption triage: one model call reads every figure/table caption and names those likely to show values of the
    # added kinds or properties (a caption need not name the kind: a histogram of particle counts, a CV giving a charge)
    if a.search_kinds and a.triage and not os.environ.get("REREAD_DRY"):
        caps = []
        for p, txt in pages.items():
            for ln in txt.splitlines():
                if re.match(r"\s*(fig\.?|figure|table)\s*\d+", ln.lower()):
                    caps.append({"page": p, "caption": ln.strip()[:220]})
        if caps:
            kd = {k: (((spec["quantities"].get("kinds") or {}).get(k) or {}).get("description", "")[:160]) for k in sorted(added) if k in kinds}
            tsys = ("You decide which figures and tables of a paper show values a curator would record for given quantity "
                    "kinds or properties. Answer JSON only.")
            tusr = ("KINDS AND PROPERTIES ADDED BY THE SCHEMA UPGRADE:\n" + "\n".join(f"- {k}: {v}" for k, v in kd.items())
                    + "\n" + "\n".join(f"- property {p}" for p in sorted(new_props))
                    + "\n\nCAPTIONS (page: caption):\n" + "\n".join(f"{c['page']}: {c['caption']}" for c in caps)
                    + '\n\nList every figure or table likely to show numbers of those kinds/properties (plotted or printed), '
                      'including generic ones (counts in a histogram, a length, an area, a frequency, a time). '
                      'JSON: {"select": [{"page": "<page>", "caption": "<first words>", "kinds": ["<kind or property>"]}]}')
            try:
                tc, tu = call(a.model, tsys, tusr, max_tokens=4000, extra={"chat_template_kwargs": {"reasoning_effort": "low"}})
                tu["stage"] = "triage"
                triage_calls.append(tu)
                for c in parse_json(tc).get("select", []):
                    for k in c.get("kinds") or ["?"]:
                        figure_candidates.append({"page": str(c.get("page")), "kind": k, "caption": str(c.get("caption"))[:200],
                                                  "by": "triage"})
            except Exception as e:
                triage_calls.append({"stage": "triage", "error": str(e)[:200]})
        seen_c = set()
        figure_candidates = [c for c in figure_candidates if not ((c["page"], c["caption"][:40], c["kind"]) in seen_c
                             or seen_c.add((c["page"], c["caption"][:40], c["kind"])))]
    if a.search_kinds:
        (folder / "work" / "figure_candidates.json").write_text(json.dumps(figure_candidates, indent=1))
    items = [it for it in items if not (it.get("record", "").startswith("page:") and it["_pages"] <= garbled)]
    for p, g_ in prop_groups.items():
        words = [w for w in p.split("_") if len(w) >= 6] + [p.replace("_", " ")]
        stated = {pg for pg, t in pages.items() if any(w in t.lower() for w in words)}
        items.append({"record": f"prop:{p}", "label": "property", "set_property": p, "on_records": g_["records"],
                      "_pages": (g_["pages"] | stated) - garbled})
        cite_pages |= g_["pages"] | stated

    # merge items of one record
    merged = {}
    for it in items:
        m = merged.setdefault(it["record"], {"record": it["record"], "label": it["label"]})
        for k, v in it.items():
            if k in ("record", "label"):
                continue
            if isinstance(v, set):
                m[k] = m.get(k, set()) | v
            elif isinstance(v, list) and isinstance(m.get(k), list):
                m[k] = m[k] + [x for x in v if x not in m[k]]
            else:
                m[k] = v
    items = list(merged.values())
    cite_pages = sorted(p for p in cite_pages if p and p in pages)

    def compact(n):
        p = {k: v for k, v in (n.get("props") or {}).items() if k not in ("evidence", "unmodeled")}
        return json.dumps({"id": n["id"], "label": n["label"], "props": p}, ensure_ascii=False)[:1500]

    system = (
        "You update one curated knowledge graph from an older schema version to a newer one. The graph is already "
        "upgraded mechanically; you re-read ONLY the passages given and record what the newer schema can now hold. "
        "Rules: record a value only if a passage states it, as printed (value in the printed unit; as_reported for the "
        "printed text when it differs), with a short VERBATIM quote copied from that page; never infer, convert or "
        "fill from convention; never change an existing value; a quantity_kind only from the declared list. If the "
        "passages do not state something, skip it. Answer with JSON only.")
    def prompt(chunk):
        pg = sorted({p for it in chunk for p in it["_pages"]} & set(pages))
        cs = {k: v for k, v in contracts.items() if any(k.split(".")[1] in json.dumps({x: y for x, y in it.items() if x != "_pages"}) for it in chunk)}
        cs = cs or {k: v for k, v in contracts.items() if any(it.get("set_property") == k.split(".")[1] for it in chunk)}
        return pg, "\n".join([
        f"SCHEMA {version} (domain {dom}). Value object fields: {', '.join(map(str, desc['value_fields']))}.",
        "NEW OR RELEVANT PROPERTIES (contract):",
        *[f"- {k}: {v}" for k, v in cs.items()],
        *[f"  comparison context: values of kind {qk} are compared by {', '.join(kinds[qk]['compared_by'])}: state it "
          f"(gauge/absolute, reference, basis ...) in the value's `basis` when the passage gives it"
          for qk in sorted({m.group(1) for v in cs.values() for m in [re.search(r"quantity (\w+)", v)] if m})
          if qk in kinds and kinds[qk].get("compared_by")],
        "DECLARED QUANTITY KINDS (name: dimensions): " + "; ".join(
            f"{k}: {','.join(v.get('dimensions') or [])}" for k, v in sorted(kinds.items())),
        "",
        "WORK ITEMS. For 'set_property' P with 'on_records': record P on EVERY listed record whose run a passage states "
        "it for; a condition stated once for a group of runs (in the experimental section, a caption, 'all tests', "
        "'unless noted') applies to every run it covers, so emit one op per covered record (and, for a list property, "
        "one per reactant/stream). Skip a record the passages do not cover. "
        "Ignore text that is OCR noise (garbled symbols, broken numbers): never record a value from it. For 'consider' properties: set them only where a passage states the value for that record. For 'unmodeled_notes': if the newer schema can now hold what a note says "
        "(a declared property or kind), record it and resolve the note; otherwise leave the note. For 'task' on a "
        "Variable: pick the declared kind that fits its definition and unit. For 'find_values_of_kinds' on a page: "
        "record every value of those kinds the page prints in its text or tables (not in figures), each as an add_value on "
        "the candidate record it belongs to (the test, characterization or analysis that measured it), unless that record "
        "already holds it. A value that belongs in a list (result_values and "
        "the like) is an add_value with its own snake_case id and a Variable (create one with new_variable when no existing "
        "Variable fits; give it the declared kind). One add_value per printed value.",
        *[json.dumps({k: v for k, v in it.items() if k != "_pages"}, ensure_ascii=False) for it in chunk],
        "",
        "SCOPE: you may ONLY (a) set_value one of these properties: " + ", ".join(sorted(new_props)) + "; (b) add_value to "
        "result_values with a Variable whose quantity_kind is one of the kinds this upgrade added: "
        + ", ".join(sorted(k for k in added if k in kinds)) + "; (c) set_kind on a Variable; (d) new_variable for (b); "
        "(e) resolve_note. Anything else (other properties, conditions, settings, nested paths) is out of scope: skip it, "
        "even if the passage states it.",
        "",
        "THE RECORDS (current content, evidence omitted):",
        *[compact(nodes[r]) for r in dict.fromkeys(
            [it["record"] for it in chunk if it["record"] in nodes] + [c for it in chunk for c in it.get("candidate_records", [])]
            + [c for it in chunk for c in it.get("on_records", [])])],
        "",
        "PASSAGES (page texts):",
        *[f"[page {p}]\n{pages[p]}" for p in pg],
        "",
        'OUTPUT JSON: {"ops": [{"op": "set_value", "record": "<id>", "property": "<name>", "value": {"value": <number>, '
        '"unit": "<printed unit>", "as_reported": "<printed text>", ...other value fields the contract asks}, '
        '"quote": "<verbatim, <= 200 chars>", "page": "<page>"}, {"op": "set_kind", "record": "<Variable id>", '
        '"quantity_kind": "<declared kind>"}, {"op": "new_variable", "id": "<new id, same prefix as the record ids>", "name": "<name>", '
        '"quantity_kind": "<declared kind>", "definition": "<what is measured, in the source\'s words>"}, {"op": "add_value", "record": "<id>", '
        '"property": "<a list property such as result_values>", "value": {"id": "<snake_case, new in that list>", "variable": "<Variable id>", '
        '"value": <number>, "unit": "<printed unit>", "as_reported": "<printed text>", "target": "<id, if the value is of a species/component>"}, '
        '"quote": "<verbatim>", "page": "<page>"}, {"op": "resolve_note", "record": "<id>", "note": "<the exact note text>"}]}. '
        'Be brief: only "ops" (do not list what is not stated); quotes of at most 120 characters; leave out fields '
        'that are empty or repeat the value and unit; no explanations.',
    ])
    pitems = [it for it in items if it.get("set_property")]
    rest = [it for it in items if not it.get("set_property")]
    chunks = [[it] for it in pitems] + [rest[i:i + a.chunk] for i in range(0, len(rest), a.chunk)]
    if os.environ.get("REREAD_DRY"):
        print(json.dumps({"items": len(items), "chunks": [(len(c), len(prompt(c)[1])) for c in chunks]}))
        sys.exit(0)
    t0 = time.time()
    log = {"items": len(items), "pages": cite_pages, "chunks": len(chunks), "calls": list(triage_calls),
           "kind_search": log_search, "figure_candidates": len(figure_candidates)}
    from concurrent.futures import ThreadPoolExecutor
    def run(chunk):
        pg, user = prompt(chunk)
        content, usage = call(a.model, system, user, extra={"chat_template_kwargs": {"reasoning_effort": a.effort}})
        try:
            return parse_json(content), usage
        except Exception as e:
            usage["error"] = f"answer not JSON: {e}: {content[:200]}"
            return {"ops": [], "not_stated": []}, usage
    ans = {"ops": [], "not_stated": []}
    ops_file = folder / "work" / "reread_ops.json"
    if a.reuse_ops and ops_file.exists():
        cached = json.loads(ops_file.read_text())
        ans, log["calls"] = cached["ans"], cached["calls"]
        items_run = False
    else:
        items_run = True
    if items and items_run:
        seen_ = set()
        for pass_ in range(a.passes):
            temp = 0.0 if pass_ == 0 else 0.7
            def run_p(chunk, temp=temp, pass_=pass_):
                pg, user = prompt(chunk)
                if pass_ > 0 and a.pass2 == "additions":
                    done_ = first_ops.get(id(chunk), [])
                    lines_ = [f"{o.get('op')} {str(o.get('record', o.get('id', ''))).rsplit('/', 1)[-1]} "
                              f"{o.get('property') or o.get('quantity_kind') or ''} "
                              f"{(o.get('value') or {}).get('value') if isinstance(o.get('value'), dict) else ''} "
                              f"{(o.get('value') or {}).get('unit', '') if isinstance(o.get('value'), dict) else ''}"
                              for o in done_]
                    user += ("\n\nA FIRST READING ALREADY RECORDED THESE (do not repeat them):\n" + ("\n".join(lines_) or "(nothing)")
                             + "\nRead the passages again and output ONLY what it missed (other records the same "
                               "stated condition covers, other values of the added kinds/properties, notes it left). "
                               "Output an empty ops list if nothing is missing.")
                content, usage = call(a.model, system, user, extra={"chat_template_kwargs": {"reasoning_effort": a.effort},
                                                                    "temperature": temp})
                try:
                    return parse_json(content), usage
                except Exception as e:
                    usage["error"] = f"answer not JSON: {e}: {content[:200]}"
                    return {"ops": [], "not_stated": []}, usage
            if pass_ == 0 or a.pass2 == "all":
                run_chunks = chunks
            elif a.pass2 == "empty":
                run_chunks = [c for c, n_ops in zip(chunks, ops_per_chunk) if n_ops == 0]
            else:                                         # "additions": every chunk, told what pass 1 recorded
                run_chunks = chunks
            if not run_chunks:
                break
            with ThreadPoolExecutor(max_workers=a.parallel) as ex:
                results_ = list(ex.map(run_p, run_chunks))
            if pass_ == 0:
                ops_per_chunk = [len(r.get("ops", [])) for r, _ in results_]
                first_ops = {id(c): r.get("ops", []) for c, (r, _) in zip(run_chunks, results_)}
            for res, usage in results_:
                    usage["pass"] = pass_ + 1
                    log["calls"].append(usage)
                    for o in res.get("ops", []):
                        v_ = o.get("value") if isinstance(o.get("value"), dict) else {}
                        key = json.dumps([o.get("op"), o.get("record"), o.get("property"), o.get("quantity_kind"), o.get("id"),
                                          v_.get("value"), v_.get("unit"), v_.get("target"), v_.get("stream"), o.get("note")],
                                         sort_keys=True, default=str) if not isinstance(o.get("value"), list) else json.dumps(o, sort_keys=True, default=str)
                        if key not in seen_:
                            seen_.add(key)
                            ans["ops"].append(o)
                    ans["not_stated"] += res.get("not_stated", []) if pass_ == 0 else []

    if items_run:
        ops_file.write_text(json.dumps({"ans": ans, "calls": log["calls"]}, ensure_ascii=False))

    # ---------------------------------------------------------------- 3 apply, validating each change
    def errors_of(record_id):
        r = pgraph.validate(doc, spec, texts)
        return [e for e in r.errors if e.get("record") == record_id]

    applied, refused = [], []
    prefix = next((n["id"].rsplit("/", 2)[0] + "/" for n in doc["nodes"] if n["label"] == "Variable"), "")
    for op in [o for o in ans.get("ops", []) if o.get("op") == "new_variable"]:
        try:
            vid = op["id"] if re.match(r"^[a-z]+:", op["id"]) else prefix + op["id"].lstrip("/")
            if vid in nodes:
                refused.append((op, "id taken"))
                continue
            if op.get("quantity_kind") not in kinds:
                refused.append((op, "kind not declared"))
                continue
            node = {"id": vid, "label": "Variable", "props": {"name": op.get("name") or vid.rsplit("/", 1)[-1], "scale": "quantitative",
                    "quantity_kind": op["quantity_kind"], **({"definition": op["definition"]} if op.get("definition") else {})}}
            doc["nodes"].append(node)
            nodes[vid] = node
            op["id"] = vid
            applied.append(op)
        except Exception as e:
            refused.append((op, f"malformed: {e}"))
    vid_map = {o.get("id", "").rsplit("/", 1)[-1]: o["id"] for o in applied if o.get("op") == "new_variable"}
    def resolve(ref, prefer=("ChemicalSpecies",)):
        """A record reference the model wrote short ("H2", "air", "species/h2") -> the record's id, or None."""
        if not isinstance(ref, str):
            return None
        if ref in nodes:
            return ref
        if prefix + ref.lstrip("/") in nodes:
            return prefix + ref.lstrip("/")
        key = ref.rsplit("/", 1)[-1].lower()
        hits = [n for n in doc["nodes"] if n["id"].rsplit("/", 1)[-1].lower() == key
                or str((n.get("props") or {}).get("formula", "")).lower() == key
                or str((n.get("props") or {}).get("name", "")).lower() == key]
        hits.sort(key=lambda n: n["label"] not in prefer)
        return hits[0]["id"] if hits else None
    def is_list_prop(rec, prop):
        n_ = nodes.get(rec) or {}
        return prop in LIST_PROPS or str(contracts.get(f"{n_.get('label')}.{prop}", "")).startswith("list[")
    def scalar_of(rec, prop, value):
        """A property that holds one plain value (enum, integer, number, string, boolean), not a value object:
        (the value to write, None) or (None, why it cannot be written); (None, None) when the property takes value objects."""
        n_ = nodes.get(rec) or {}
        c_ = str(contracts.get(f"{n_.get('label')}.{prop}", "")).strip()
        m_ = re.match(r"(enum\[([^\]]*)\]|integer|number|string|boolean)(?![\w[])", c_)
        if not m_:
            return None, None
        x = value
        if isinstance(x, dict):
            x = next((x[k] for k in ("text_value", "value", "boolean_value") if x.get(k) not in (None, "")), None)
        if m_.group(2) is not None:
            opts = m_.group(2).split("|")
            x = str(x or "").strip().lower().replace(" ", "_")
            return (x, None) if x in opts and x != "not_reported" else (None, f"not one of {opts}")
        if m_.group(1) == "integer":
            try:
                xf = float(x)
            except (TypeError, ValueError):
                return None, "not an integer"
            return (int(xf), None) if xf == int(xf) else (None, "not an integer")
        if m_.group(1) == "number":
            return (x, None) if isinstance(x, (int, float)) and not isinstance(x, bool) else (None, "not a number")
        if m_.group(1) == "boolean":
            return (x, None) if isinstance(x, bool) else (None, "not true or false")
        return (str(x), None) if x not in (None, "") else (None, "empty")
    ops_ = []
    for o in ans.get("ops", []):
        if o.get("op") in ("set_value", "add_value") and is_list_prop(o.get("record"), o.get("property")):
            vals_ = o.get("value") if isinstance(o.get("value"), list) else [o.get("value")]
            ops_ += [{**o, "op": "add_value", "value": v} for v in vals_ if isinstance(v, dict)]
        elif o.get("op") == "add_value" and isinstance(o.get("value"), list):
            ops_ += [{**o, "value": v} for v in o["value"] if isinstance(v, dict)]
        else:
            ops_.append(o)
    ans["ops"] = ops_
    for op in sorted(ans.get("ops", []), key=lambda o: o.get("op") == "resolve_note"):
      if op.get("op") == "new_variable":
        continue
      try:
          n = nodes.get(op.get("record"))
          if n is None:
              refused.append((op, "unknown record"))
              continue
          props = n.setdefault("props", {})
          snapshot = json.dumps(props)
          if op.get("op") == "set_value" and op.get("property") not in new_props:
              refused.append((op, "out of scope: not a property this upgrade added"))
              continue
          if op.get("op") == "add_value" and op.get("property") not in LIST_PROPS and op.get("property") not in new_props:
              refused.append((op, "out of scope: add_value only to result_values or a list property this upgrade added"))
              continue
          scalar, why_s = (scalar_of(op.get("record"), op.get("property"), op.get("value"))
                           if op.get("op") == "set_value" else (None, None))
          if why_s:
              refused.append((op, f"{op.get('property')}: {why_s}"))
              continue
          if scalar is not None:     # one plain value: the quote is still checked against the page, then by the checker
              op["value"] = {"value": scalar} if not isinstance(op.get("value"), dict) else op["value"]
              op["scalar"] = scalar
          if op.get("op") in ("set_value", "add_value") and not isinstance(op.get("value"), dict):
              refused.append((op, "value is not one value object"))
              continue
          if op.get("op") in ("set_value", "add_value"):
              m_ = re.search(r"S?\d+", str(op.get("page", "")))
              pg = m_.group(0) if m_ else ""
              q = op.get("quote") or ""
              mq = match_text(q)
              if q and (pg not in pages or mq not in match_text(pages[pg])):   # the page named wrong: find the quote
                  on = [p for p in pages if mq in match_text(pages[p])]
                  pg = on[0] if len(on) == 1 else pg
              if q and (pg not in pages or mq not in match_text(pages[pg])):   # repair: the page's own text around the value
                import difflib
                val_ = (op.get("value") or {})
                needles = [str(val_.get("as_reported") or ""), str(val_.get("value") or "")]
                best = (0.0, None, None)
                for p_ in ([pg] if pg in pages else []) + [x for x in pages if x != pg]:
                    raw = pages[p_]
                    for nd in [x for x in needles if len(x) >= 2]:
                        for m_ in re.finditer(re.escape(nd), raw):
                            a0 = max(0, m_.start() - len(q)); a1 = min(len(raw), m_.end() + len(q))
                            sm = difflib.SequenceMatcher(None, raw[a0:a1], q)
                            blk = sm.find_longest_match(0, a1 - a0, 0, len(q))
                            r_ = sm.ratio() * 2 * (a1 - a0) / (a1 - a0 + len(q))
                            span = raw[a0:a1]
                            i0 = max(0, (m_.start() - a0) - len(q) // 2); cand_q = " ".join(span[i0:i0 + max(len(q), 40)].split())
                            rr = difflib.SequenceMatcher(None, cand_q.lower(), q.lower()).ratio()
                            if rr > best[0] and match_text(cand_q) in match_text(raw):
                                best = (rr, p_, cand_q)
                if best[0] >= 0.6:
                    q, pg, mq = best[2], best[1], match_text(best[2])
                    op["quote"], op["quote_repaired"] = q, True
              if pg not in pages or not q or mq not in match_text(pages[pg]):
                  refused.append((op, "quote not verbatim on its page"))
                  continue
              if sum(c.isalnum() for c in q) < 0.5 * len(q.replace(" ", "")) or re.search(r"[©•»«■]", q):
                  refused.append((op, "quote is OCR noise"))
                  continue
              unit_ = str((op.get("value") or {}).get("unit") or "").strip()
              why_ = None if "scalar" in op else unit_refusal(contracts.get(f"{n['label']}.{op.get('property')}", ""), op.get("property"), unit_,
                                  q + " " + str((op.get("value") or {}).get("as_reported") or ""))
              if why_:
                  refused.append((op, why_))
                  if why_.startswith("unit") and "prefix" in why_:      # the page image settles the prefix
                      fc_path = folder / "work" / "figure_candidates.json"
                      fc_ = json.loads(fc_path.read_text()) if fc_path.exists() else []
                      fc_.append({"page": pg, "kind": "unit prefix check", "caption": f"page {pg}: a value printed as "
                                  f"'{(op.get('value') or {}).get('as_reported') or unit_}' (OCR may read the micro sign "
                                  "as p); read it and its unit from the page image"})
                      fc_path.write_text(json.dumps(fc_, indent=1))
                  continue
              op["page"] = pg
              if op["op"] == "set_value" and op.get("property") in props:
                  refused.append((op, "the record already has this property"))
                  continue
              if op["op"] == "add_value" and not isinstance(props.get(op.get("property"), []), list):
                  refused.append((op, "not a list property"))
                  continue
              ev = props.setdefault("evidence", [])
              ids = {e.get("id") for e in ev}
              k = len(ev) + 1
              while f"r{k}" in ids:
                  k += 1
              ev.append({"id": f"r{k}", "source": src, "locator": f"p. {pg}", "kind": "text", "quote": q})
              if "scalar" in op:      # a plain value cites no evidence item (as curated graphs hold it); its quote
                  ev.pop()             # was checked on the page and goes to the checker
                  props[op["property"]] = op["value"] = op["scalar"]
                  errs = errors_of(n["id"])
                  if errs:
                      n["props"] = json.loads(snapshot)
                      refused.append((op, "validation: " + errs[0].get("message", "")[:150]))
                  else:
                      applied.append(op)
                  continue
              v = {"status": "present", **(op.get("value") or {}), "evidence_ids": [f"r{k}"]}
              if v.get("qualifier") and v["qualifier"] not in ("exact", "approximate"):
                  v["qualifier"] = "approximate" if re.search(r"about|approx|~|circa|around", str(v["qualifier"]), re.I) else None
                  if v["qualifier"] is None:
                      v.pop("qualifier")
              if "value" not in v and "lower" not in v and "interval_lower" in v and "uncertainty" not in v:
                  v["lower"], v["upper"] = v.pop("interval_lower"), v.pop("interval_upper", None)
                  if v["upper"] is None:
                      v.pop("upper")
              if isinstance(v.get("target"), str) and v["target"] not in nodes:
                  t_ = resolve(v["target"])
                  if t_ is None:
                      refused.append((op, f"target {v['target']!r} is no record"))
                      props.update(json.loads(snapshot))
                      continue
                  v["target"] = t_
              # comparison contexts (e.g. pressure_convention): settle them from the printed text, in canonical words
              mk = re.search(r"quantity (\w+)", contracts.get(f"{n['label']}.{op['property']}", ""))
              qk = mk.group(1) if mk else None
              for ctx in (kinds.get(qk) or {}).get("compared_by") or []:
                  cdef = (spec["quantities"].get("contexts") or {}).get(ctx) or {}
                  def found(text):
                      t = " " + re.sub(r"[^a-z()]+", " ", str(text).lower()) + " "
                      tt = str(text).lower()
                      for name, vv in (cdef.get("values") or {}).items():
                          for term in vv.get("terms") or []:
                              if f" {term} " in t or (len(term) >= 3 and re.search(rf"(?<![a-z]){re.escape(term)}(?![a-z])|[a-z]{re.escape(term)}$", tt)):
                                  return name
                      return None
                  stated = any(found(v.get(f, "")) for f in cdef.get("read_from") or [] if f in ("unit", "basis", "definition"))
                  if not stated or (v.get("basis") and found(v["basis"]) and v["basis"] not in (cdef.get("values") or {})):
                      canon = found(v.get("basis", "")) or found(v.get("as_reported", "")) or found(q)
                      if canon:
                          v["basis"] = canon
              if op["op"] == "add_value":
                  var = v.get("variable")
                  if isinstance(var, str) and var not in nodes:
                      v["variable"] = vid_map.get(var.rsplit("/", 1)[-1]) or resolve(var, ("Variable",)) or var
                  vk = ((nodes.get(v.get("variable")) or {}).get("props") or {}).get("quantity_kind")
                  if op["property"] in LIST_PROPS and vk not in added:
                      refused.append((op, f"out of scope: Variable kind {vk!r} was not added by this upgrade"))
                      props.update(json.loads(snapshot))
                      continue
                  same = [x for x in props.get(op["property"], []) if isinstance(x, dict) and x.get("value") == v.get("value")
                          and (x.get("variable") == v.get("variable") or x.get("unit") == v.get("unit"))
                          and x.get("target") == v.get("target") and x.get("stream") == v.get("stream")
                          and x.get("definition") == v.get("definition")]
                  if same:
                      refused.append((op, "already recorded on this record"))
                      props.update(json.loads(snapshot))
                      continue
                  ids_ = {x.get("id") for x in props.get(op["property"], []) if isinstance(x, dict)}
                  if v.get("id") and v["id"] in ids_:
                      base_, k_ = v["id"], 2
                      while f"{base_}_{k_}" in ids_:
                          k_ += 1
                      v["id"] = f"{base_}_{k_}"
                  if v.get("id") and v["id"] in ids_:
                      refused.append((op, "value id taken"))
                      props.update(json.loads(snapshot))
                      continue
                  props.setdefault(op["property"], []).append(v)
              else:
                  props[op["property"]] = v
          elif op.get("op") == "set_kind":
              if op.get("quantity_kind") not in kinds:
                  refused.append((op, "kind not declared"))
                  continue
              props["quantity_kind"] = op["quantity_kind"]
          elif op.get("op") == "resolve_note" and not any(o.get("record") == op.get("record") and o.get("op") in
                                                        ("set_value", "add_value", "set_kind") and "scalar" not in o
                                                        for o in applied):   # a plain field holds no note's content
              refused.append((op, "nothing recorded on this record in this run: the note stays"))
              continue
          elif op.get("op") == "resolve_note":
              um = props.get("unmodeled") or []
              if op.get("note") not in um:
                  refused.append((op, "note not found"))
                  continue
              um.remove(op["note"])
              if not um:
                  props.pop("unmodeled", None)
          else:
              refused.append((op, "unknown op"))
              continue
          errs = errors_of(n["id"])
          if errs:
              n["props"] = json.loads(snapshot)
              refused.append((op, "validation: " + errs[0].get("message", "")[:150]))
          else:
              applied.append(op)
      except Exception as e:
        refused.append((op, f"malformed: {e}"))

    # ---------------------------------------------------------------- 4 checker
    vals = [op for op in applied if op.get("op") in ("set_value", "add_value")]
    if vals and a.checker:
        csys = ("You check values extracted from a paper. For each item, say whether the quote supports the value "
                "and unit exactly as given, for that record and property. Answer JSON only: "
                '{"verdicts": [{"i": <n>, "ok": true|false, "why": "<one line>"}]}')
        cusr = "\n".join(f"{i}. record {op['record']} ({nodes[op['record']]['label']}), property {op['property']} "
                         f"[{contracts.get(nodes[op['record']]['label'] + '.' + op['property'], '')[:200]}]: "
                         f"value {json.dumps(op['value'], ensure_ascii=False)}; quote (p. {op['page']}): \"{op['quote']}\""
                         for i, op in enumerate(vals))
        c2, u2 = call(a.checker, csys, cusr, max_tokens=4000, extra={"chat_template_kwargs": {"thinking": False}})
        log["calls"].append(u2)
        try:
            verdicts = {v["i"]: v for v in parse_json(c2).get("verdicts", [])}
        except Exception:
            verdicts = {}
            log["checker_error"] = c2[:300]
        for i, op in enumerate(vals):
            v = verdicts.get(i)
            if v and not v.get("ok"):
                n = nodes[op["record"]]
                if op["op"] == "add_value":
                    n["props"][op["property"]] = [x for x in n["props"].get(op["property"], []) if x.get("id") != op["value"].get("id")]
                    if not n["props"][op["property"]]:
                        n["props"].pop(op["property"])
                else:
                    n["props"].pop(op["property"], None)
                eid = op.get("_eid")
                applied.remove(op)
                refused.append((op, "checker: " + str(v.get("why"))[:150]))
    # drop evidence items no value cites any more (from undone values)
    for n in doc["nodes"]:
        p = n.get("props") or {}
        cited = set(re.findall(r'"evidence_ids": \[([^\]]*)\]', json.dumps({k: v for k, v in p.items() if k != "evidence"})))
        cited = {x.strip().strip('"') for c in cited for x in c.split(",")}
        if p.get("evidence"):
            p["evidence"] = [e for e in p["evidence"] if not str(e.get("id", "")).startswith("r") or e["id"] in cited]

    # new Variables nothing cites are removed
    used = json.dumps([n.get("props") for n in doc["nodes"]])
    for op in [o for o in applied if o.get("op") == "new_variable"]:
        if used.count(f'"{op["id"]}"') == 0:
            doc["nodes"] = [x for x in doc["nodes"] if x["id"] != op["id"]]
            applied.remove(op)
            refused.append((op, "unused"))

    # ---------------------------------------------------------------- 5 write and validate
    doc["links"] = [e for e in doc["links"] if e.get("type") != "REPORTED_IN"] + pgraph.derive_reported_in(doc)
    (folder / a.out).write_text(json.dumps(doc, indent=1, ensure_ascii=False))
    final = pgraph.validate(doc, spec, texts)
    log.update({"seconds": round(time.time() - t0, 1), "applied": applied, "refused": [[o, w] for o, w in refused],
                "not_stated": ans.get("not_stated", []), "errors": len(final.errors),
                "tokens_in": sum(c.get("prompt_tokens", 0) for c in log["calls"]),
                "tokens_out": sum(c.get("completion_tokens", 0) for c in log["calls"])})
    (folder / "work" / "reread_log.json").write_text(json.dumps(log, indent=1, ensure_ascii=False))
    print(json.dumps({k: log[k] for k in ("items", "pages", "tokens_in", "tokens_out", "seconds", "errors")}
                     | {"applied": len(applied), "refused": len(refused), "not_stated": len(log["not_stated"])}))
    for op in applied:
        print("  +", op.get("op"), short(op.get("record", "")), op.get("property") or op.get("quantity_kind") or "",
              json.dumps(op.get("value"), ensure_ascii=False)[:120] if op.get("value") else (op.get("note") or "")[:80])
    for op, why in refused:
        print("  -", op.get("op"), short(op.get("record", "")), op.get("property") or op.get("quantity_kind") or "", "|", why)


if __name__ == "__main__":
    main()
