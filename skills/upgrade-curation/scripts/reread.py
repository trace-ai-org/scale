#!/usr/bin/env python3
"""Re-read an upgraded curation for what the newer schema can hold, on a model behind an API (step 3 of the
upgrade-curation skill, automated): only the passages the worklist names, never whole papers.

    python3 reread.py <folder> --upgraded <upgraded graph> --report <upgrade-...json> --out <graph>
                      --api-base-url <url> --model <curator model> --checker <checker model>
                      [--api-key-name llm_api_key] [--api-key-env VAR] [--effort low] [--passes 1] [--parallel 4]
                      [--reuse-ops] [--no-triage] [--no-search-kinds] [--no-hits] [--no-spread] [--no-retype]

<folder> holds the source's page texts (work/texts) and receives work/reread_ops.json, work/reread_log.json and
work/figure_candidates.json. The mechanical upgrade is done before:
`scale graph upgrade <graph> --to <version> --report-dir <folder> --enrich <Label.property> ... --write-to <upgraded>`.

1. Work items, from the report and the graph: each property the records could now hold (its contract and the
   records' pages), the records' `unmodeled` notes the new schema may now hold, Variables whose quantity_kind is
   missing or undeclared, the pages that print a value of a newly declared kind (its words and units), and every
   number a page prints with a unit the schema reads as a dimension an added kind or property takes, unless the
   graph already holds that number in that unit (value hits: the curator records each on its record or leaves it). Pages
   whose text is OCR noise are not read: their candidates, and figure and table captions that one model call
   picks as showing values of the added kinds, go to work/figure_candidates.json for a reader of the page images.
2. The curator model reads only those pages, a few items per call (`--passes` independent passes, united). One more
   call names the other records a condition stated once for a group of runs covers (an ink volume, a cell's
   area), and those copies go through the same checks (`--no-spread` leaves it out).
3. Code applies each operation: a value only with a quote found verbatim on its page (a close quote is repaired from
   the page's own text), never over an existing value, only in the scope the upgrade opened (its new properties;
   values of its new kinds in result_values); a unit that does not fit a dimensionless property, a stoichiometric
   ratio given as a utilization, and a unit with the prefix p (OCR reads the micro sign as p) are refused, the last
   sent to the page-image reader; a single number at one end of a printed range becomes the range; cell_operation
   goes only on catalytic tests and electrochemical characterizations; every change is validated and undone if it
   fails.
3b. A value the older curation kept under a free name (results.tafel_slope_x, settings.active_area) whose unit fits an
   added kind or property is moved there with its evidence: by name when the free name is that property or kind,
   otherwise as one curator call per 40 values maps it (`--no-retype` leaves this out). No page is read again.
4. The checker model, in batches, is asked whether each new value is supported by its quote and IS the quantity its
   kind or property defines (not a reference value, another layer, a difference); a category is judged with the
   record's own description; a rejected value, or one without a verdict, is undone.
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


NUM_UNIT = re.compile(r"(?<![\w.,/])(\d+(?:\.\d+)?)(?:\s*(?:[-–−~]|to)\s*(\d+(?:\.\d+)?))?\s?"
                      r"([°ΩµμÅ%A-Za-z][A-Za-z°ΩµμÅ%·⋅/^0-9\-−⁻¹²³]*"
                      r"(?:\s(?:[°ΩµμÅA-Za-z][A-Za-z°ΩµμÅ%·⋅/^0-9\-−⁻¹²³]*|[-−][123]))*)")
ELECTROCHEMICAL = re.compile(
    r"voltamm|\bLSV\b|\bCVs?\b|impedance|\bEIS\b|chrono|polari[sz]|electroly|potentiostat|galvanostat|current.interrupt"
    r"|tafel|\bECSA\b|double.layer|operando|in.situ|electrochem|stripping|\bRR?DE\b|applied (?:potential|current)"
    r"|cell voltage|\bMEA\b|flow.cell|H.cell|zero.gap|electroreduction|electrocataly|CO2RR|\bHER\b|\bOER\b|\bORR\b", re.I)


def flat_text(t):
    """A page's text on one line, a split exponent joined ("dec− 1" -> "dec−1")."""
    return re.sub(r"(?<=[A-Za-zΩ])\s?([-−])\s([123])\b", r"\1\2", " ".join(t.split()))


def unit_key(u):
    """A unit's spelling, normalized enough that 'mV dec-1', 'mV/dec' and 'mV dec−1' are one, but 'kHz' and 'Hz' two."""
    u = str(u or "").lower().replace("µ", "u").replace("μ", "u").replace("−", "-").replace("^", "")
    u = re.sub(r"[\s·*]", "", u)
    return re.sub(r"/([a-z]+)(\d?)", lambda m: m.group(1) + "-" + (m.group(2) or "1"), u)


def number_unit_hits(pages, read_unit, wanted, held, tokens=None, skip=()):
    """Every number a page prints with a unit whose dimension is in `wanted` (dimension -> the added kinds and properties
    that take it), or whose unit is one of `tokens` (a unit -> the dimensionless kinds that name it: ° for a contact
    angle), unless `held` (pairs of number and unit_key, or of number and ("token", unit), the graph holds) has it: [{page, nums, unit, takes, text}]."""
    out = []
    for pg, t in pages.items():
        if pg in skip:
            continue
        flat = flat_text(t)
        for m in NUM_UNIT.finditer(flat):
            words = m.group(3).split()
            for n_ in range(min(len(words), 3), 0, -1):          # the longest unit that reads: "mV dec-1" before "mV"
                u = " ".join(words[:n_]).rstrip(".,;:)")
                takes = None
                if tokens and u in tokens:
                    takes, vec = tokens[u], ("token", u)
                else:
                    vec = read_unit(u)
                    if vec is not None and vec in wanted:
                        takes = wanted[vec]
                if takes is None:
                    if vec is not None:
                        break                                      # a unit of another dimension
                    continue
                nums = [float(x) for x in m.groups()[:2] if x]
                hk = vec if isinstance(vec, tuple) and vec[:1] == ("token",) else ("u", unit_key(u))
                if not all((round(v, 6), hk) in held for v in nums):
                    out.append({"page": pg, "nums": nums, "unit": u, "takes": sorted(takes),
                                "text": flat[max(0, m.start() - 80): m.end() + 30]})
                break
    return out


def as_range(value, text):
    """A single number the model gave that the printed text shows as one end of a range ("5-7 um") -> the range."""
    v = value.get("value") if isinstance(value, dict) else None
    if not isinstance(v, (int, float)) or isinstance(v, bool) or "lower" in value:
        return value
    for m in re.finditer(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:–|—|-|−|to|~)\s*(\d+(?:\.\d+)?)(?![\d.])", text or ""):
        lo, hi = float(m.group(1)), float(m.group(2))
        if lo < hi and float(v) in (lo, hi):
            out = {k: x for k, x in value.items() if k != "value"}
            out["lower"], out["upper"] = lo, hi
            return out
    return value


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
    ap.add_argument("--passes", type=int, default=1, help="curator passes; their operations are united (then checked)")
    ap.add_argument("--pass2", choices=["additions", "all", "empty"], default="all",
                    help="pass 2: every chunk told what pass 1 found, asked for additions (default); 'all' = an "
                         "independent full pass; 'empty' = only chunks whose pass 1 found nothing")
    ap.add_argument("--reuse-ops", action="store_true", help="apply the operations saved by the last run (no model calls)")
    ap.add_argument("--no-triage", dest="triage", action="store_false", help="no caption triage call")
    ap.add_argument("--no-search-kinds", dest="search_kinds", action="store_false",
                    help="do not search the pages for values of the newly declared kinds")
    ap.add_argument("--parallel", type=int, default=4, help="calls at once (an endpoint may cap concurrent sessions per key)")
    ap.add_argument("--no-hits", dest="hits", action="store_false",
                    help="do not list each number the pages print in a unit of an added kind or property")
    ap.add_argument("--no-spread", dest="spread", action="store_false",
                    help="do not copy a condition stated once for a group of runs onto the other records it covers")
    ap.add_argument("--no-retype", dest="retype", action="store_false",
                    help="do not offer the old graph's untyped values to the added kinds and properties")
    a = ap.parse_args()
    folder = Path(a.folder).resolve()
    import warnings
    warnings.filterwarnings("ignore")
    from scale import pgraph, quantities, rights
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
    QC = quantities.contracts(spec)
    def read_unit(u):
        """A unit's dimension vector, or None when the schema's unit vocabulary cannot read all of it."""
        try:
            r = QC.read_unit(str(u or "").strip())
        except Exception:
            return None
        return r.vector if r.read and not r.unread else None
    def prop_dims(label, prop):
        c_ = str(((desc["labels"].get(label) or {}).get("properties") or {}).get(prop, ""))
        m_ = re.search(r"quantity \w+ \[([^\]]*)\]", c_)
        if m_:
            return {QC.dimensions[d.strip()] for d in m_.group(1).split(",") if d.strip() in QC.dimensions
                    and d.strip() != "dimensionless"}
        if re.match(r"(list\[)?value\b", c_):      # a value contract without a kind: the unit its description names
            return {v_ for u in re.findall(r"\(([^()]{1,10})\)", c_) for v_ in [read_unit(u)] if v_}
        return set()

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
    figure_candidates, log_search, hit_count = [], {}, 0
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

        # every number a page prints in a unit an added kind or property takes (the schema's unit vocabulary reads
        # the unit), unless the graph holds it: each is a numbered hit the curator records on its record or leaves
        if a.hits:
            qk_ = spec["quantities"].get("kinds") or {}
            wanted, tokens = {}, {}
            for k in new_kinds:
                for dn in qk_.get(k, {}).get("dimensions") or []:
                    if dn == "dimensionless":   # a dimensionless kind: only the unit its description names (°, ppm)
                        for u in re.findall(r"\(([^()]{1,6})\)", qk_[k].get("description", "")):
                            if u.strip() not in ("%", "1") and not re.search(r"[a-z]{4}", u):
                                tokens.setdefault(u.strip(), set()).add(k)
                    elif dn in QC.dimensions:
                        wanted.setdefault(QC.dimensions[dn], set()).add(k)
            for L, d_ in desc["labels"].items():
                for p_ in new_props & set(d_.get("properties") or {}):
                    for vec in prop_dims(L, p_):
                        wanted.setdefault(vec, set()).add(p_)
            for t_ in list(tokens):
                if t_ in ("°", "deg", "degree"):
                    for alt in ("°", "deg", "degree", "degrees"):
                        tokens.setdefault(alt, set()).update(tokens[t_])
            held = set()
            def walk_h(x):
                if isinstance(x, dict):
                    vec_ = read_unit(x.get("unit")) if x.get("unit") else None
                    for kk in ("value", "lower", "upper"):
                        if isinstance(x.get(kk), (int, float)) and not isinstance(x.get(kk), bool):
                            held.add((round(float(x[kk]), 6), ("u", unit_key(x.get("unit")))))
                            held.add((round(float(x[kk]), 6), ("token", str(x.get("unit") or "").strip())))
                    for vv in x.values():
                        walk_h(vv)
                elif isinstance(x, list):
                    for vv in x:
                        walk_h(vv)
            for n_ in doc["nodes"]:
                walk_h({k_: v_ for k_, v_ in (n_.get("props") or {}).items() if k_ != "evidence"})
            hits_ = number_unit_hits(pages, read_unit, wanted, held, tokens)
            holds_rv = {L for L, d_ in desc["labels"].items() if "result_values" in (d_.get("properties") or {})}
            by_page = {}
            for h in hits_:
                by_page.setdefault(h["page"], []).append(h)
            nh = 0
            for p, hs in by_page.items():
                cite = [n["id"] for n in doc["nodes"]
                        if any(page_of(e.get("locator"), pages) == p for e in (n.get("props") or {}).get("evidence") or [])]
                for i0 in range(0, len(hs), 12):
                    chunk_h = hs[i0:i0 + 12]
                    props_ = {t for h in chunk_h for t in h["takes"] if t in new_props}
                    cand = [r for r in cite if nodes[r]["label"] in holds_rv][:10]
                    if len(cand) < 4:          # a methods page few records cite: the runs it describes are elsewhere
                        cand += [n["id"] for n in doc["nodes"] if n["label"] in holds_rv and n["label"] != "Variable"
                                 and n["id"] not in cand][:16]
                    for p_ in sorted(props_):    # records that can hold the property: those citing the page first
                        has = [n["id"] for n in doc["nodes"] if p_ in ((desc["labels"].get(n["label"]) or {}).get("properties") or {})]
                        cand += [r for r in has if r in cite][:6] or has[:6]
                        for r in has[:6]:
                            contracts.setdefault(f"{nodes[r]['label']}.{p_}",
                                                 str(((desc["labels"].get(nodes[r]["label"]) or {}).get("properties") or {}).get(p_, ""))[:700])
                    vh = []
                    for h in chunk_h:
                        nh += 1
                        vh.append({"hit": f"h{nh}", "takes": h["takes"], "text": h["text"]})
                    items.append({"record": f"hits:{p}#{i0 // 12}", "label": "page", "value_hits": vh,
                                  "candidate_records": list(dict.fromkeys(cand)), "_pages": {p}})
            hit_count = nh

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
        "already holds it. For 'value_hits': each hit is a number the page prints in a unit that one of the kinds or "
        "properties in its 'takes' has; record the hit when it IS a value of one of them for one of the candidate records "
        "(add_value to result_values with a Variable of that kind, or set_value of that property on the record it "
        "describes), and leave it when it is something else (a value of another quantity, a reference or calibration "
        "value, a difference or change, a part the property does not describe). A printed range is one value with "
        "lower and upper, never one end. A value that belongs in a list (result_values and "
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
            + [c for it in chunk for c in it.get("on_records", [])])][:24],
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
        print(json.dumps({"items": len(items), "hits": hit_count, "hit_items": sum(1 for it in items if it.get("value_hits")), "chunks": [(len(c), len(prompt(c)[1])) for c in chunks]}))
        sys.exit(0)
    t0 = time.time()
    log = {"items": len(items), "pages": cite_pages, "chunks": len(chunks), "calls": list(triage_calls),
           "kind_search": log_search, "hits": hit_count, "figure_candidates": len(figure_candidates)}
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
                usage = {"model": a.model, "prompt_tokens": 0, "completion_tokens": 0}
                for try_ in range(2):                    # an answer that is not JSON is asked once more
                    try:
                        content, usage = call(a.model, system, user, extra={"chat_template_kwargs": {"reasoning_effort": a.effort},
                                                                            "temperature": temp if try_ == 0 else 0.3})
                    except RuntimeError as e:              # a refused request (too long a prompt): read it in halves
                        if len(chunk) > 1:
                            h = len(chunk) // 2
                            (r1, u1), (r2, u2) = run_p(chunk[:h]), run_p(chunk[h:])
                            u = {k: u1.get(k, 0) + u2.get(k, 0) for k in ("prompt_tokens", "completion_tokens", "seconds")}
                            u.update(model=a.model, split=str(e))
                            if u1.get("error") or u2.get("error"):
                                u["error"] = u1.get("error") or u2.get("error")
                            return {"ops": r1.get("ops", []) + r2.get("ops", []),
                                    "not_stated": r1.get("not_stated", []) + r2.get("not_stated", [])}, u
                        usage["error"] = f"request refused: {e}"
                        break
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

    # spread: a condition the paper states once for a group of runs (an ink volume, a counter-electrode area, an
    # electrode's area) belongs on every record it covers. One call sees the values read so far, with their quotes, and
    # the sibling records with their descriptions, and names the others each value covers; copies go through the same
    # checks and the checker.
    spread_ran = False
    if a.spread and ans["ops"] and not any(c.get("stage") == "spread" for c in log["calls"]):
        spread_ran = True
        def rid_of(r):
            r = str(r or "")
            return r if r in nodes else next((k for k in nodes if k.endswith("/" + r.lstrip("/"))), None)
        def desc_of(rid):
            p_ = nodes[rid].get("props") or {}
            return "; ".join(f"{k}: {str(p_[k])[:70]}" for k in ("name", "test_kind", "experiment_kind", "technique",
                             "method", "approach", "goal", "description") if p_.get(k))[:220]
        src_ops = [(i, o, rid_of(o.get("record"))) for i, o in enumerate(ans["ops"])
                   if o.get("op") in ("set_value", "add_value") and o.get("quote")]
        src_ops = [(i, o, r) for i, o, r in src_ops if r]
        sibs = {}
        for _, o, r in src_ops:
            lbl = nodes[r]["label"]
            if lbl not in sibs:
                sibs[lbl] = [k for k, n in nodes.items() if n["label"] == lbl]
        src_ops = [(i, o, r) for i, o, r in src_ops if 1 < len(sibs[nodes[r]["label"]]) <= 60]
        if src_ops:
            rec_lines = [f"{short(k)} ({lbl}): {desc_of(k)}" for lbl in sorted({nodes[r]["label"] for _, _, r in src_ops})
                         for k in sibs[lbl]]
            val_lines = [f"v{j}: {short(r)} {o.get('property')} = "
                         f"{json.dumps({k: x for k, x in o['value'].items() if k in ('value', 'lower', 'upper', 'unit', 'text_value', 'definition', 'stream')}, ensure_ascii=False) if isinstance(o.get('value'), dict) else o.get('value')}"
                         f" | quote: \"{str(o.get('quote'))[:220]}\"" for j, (_, o, r) in enumerate(src_ops)]
            ssys = ("Values were read from a paper, each on one record. A condition the paper states once for a group of "
                    "runs, samples or electrodes (a shared procedure, material or setup) belongs on every record it "
                    "covers. For each value, list the OTHER records (from the list, same label) the quoted statement "
                    "covers, judged from the quote and the records' descriptions; none when the value is specific to its "
                    "record (a result, a run's own setting). Answer JSON only: "
                    '{"spread": {"v<n>": ["<record>", ...]}} listing only values that cover other records.')
            susr = "RECORDS:\n" + "\n".join(rec_lines) + "\n\nVALUES:\n" + "\n".join(val_lines)
            try:
                sc, su = call(a.model, ssys, susr, max_tokens=6000,
                              extra={"chat_template_kwargs": {"reasoning_effort": a.effort}})
            except RuntimeError as e_:
                sc, su = "", {"model": a.model, "error": str(e_)}
            su["stage"] = "spread"
            log["calls"].append(su)
            try:
                smap = parse_json(sc).get("spread") or {}
            except Exception as e_:
                smap, su["error"] = {}, f"answer not JSON: {e_}"
            n_sp = 0
            for key_, recs in smap.items():
                m_ = re.match(r"v(\d+)$", str(key_))
                if not m_ or int(m_.group(1)) >= len(src_ops) or not isinstance(recs, list):
                    continue
                _, o, r0 = src_ops[int(m_.group(1))]
                for rr in recs[:60]:
                    r1 = rid_of(rr)
                    if not r1 or r1 == r0 or nodes[r1]["label"] != nodes[r0]["label"]:
                        continue
                    o2 = json.loads(json.dumps(o))
                    o2["record"], o2["spread_from"] = r1, short(r0)
                    ans["ops"].append(o2)
                    n_sp += 1
            log["spread"] = n_sp

    if items_run or spread_ran:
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
          if op.get("property") == "cell_operation" and not (n["label"] == "CatalyticTest" or (
                  n["label"] == "Characterization" and ELECTROCHEMICAL.search(
                      n["id"] + " " + json.dumps({k: v for k, v in props.items() if k != "evidence"}, ensure_ascii=False)))):
              refused.append((op, "cell_operation: not an electrochemical test or characterization"))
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
              parts_ = [match_text(x) for x in re.split(r"\.\.\.|…", q) if len(x.strip()) >= 6]
              if len(parts_) > 1 and (pg not in pages or mq not in match_text(pages[pg])):   # a quote cut with "...":
                  on = [p for p in ([pg] if pg in pages else []) + list(pages)                # each piece on one page
                        if all(x in match_text(pages[p]) for x in parts_)]
                  if on:
                      pg, mq = on[0], max(parts_, key=len)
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
              if "scalar" not in op:
                  op["value"] = as_range(op.get("value"), q + " " + str((op.get("value") or {}).get("as_reported") or ""))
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
              if isinstance(v.get("at"), dict):          # one condition given bare: the schema holds a list
                  v["at"] = [v["at"]]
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
                  op["_stored"] = v           # the entry itself: a refusal later removes exactly this one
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

    # ---------------------------------------------------------------- 3b re-type the old graph's untyped values
    # A value the older curation kept under a free name (results.tafel_slope_x, settings.active_area) whose unit has a
    # dimension an added kind or property takes: the curator says which kind or property it is (or none), from its name,
    # definition and quote; code moves it (its evidence kept) and validates. No page is read again.
    if a.retype:
        qk_ = spec["quantities"].get("kinds") or {}
        kind_dims = {}
        for k in added & set(kinds):
            for dn in qk_.get(k, {}).get("dimensions") or []:
                if dn in QC.dimensions and dn != "dimensionless":
                    kind_dims.setdefault(QC.dimensions[dn], set()).add(k)
        entries = []
        for n in doc["nodes"]:
            lp = (desc["labels"].get(n["label"]) or {}).get("properties") or {}
            props = n.get("props") or {}
            ev = {e.get("id"): e for e in props.get("evidence") or [] if isinstance(e, dict)}
            for pk, pv in props.items():
                if pk in ("evidence", "result_values") or not isinstance(pv, dict) or "status" in pv:
                    continue
                for key, v in pv.items():
                    if not (isinstance(v, dict) and v.get("status") == "present"
                            and isinstance(v.get("value", v.get("lower")), (int, float))):
                        continue
                    vec = read_unit(v.get("unit"))
                    if vec is None:
                        continue
                    ks = sorted(kind_dims.get(vec, set())) if "result_values" in lp else []
                    ps = sorted(p_ for p_ in new_props if p_ in lp and p_ not in props and vec in prop_dims(n["label"], p_))
                    if not ks and not ps:
                        continue
                    eids = [i for i in v.get("evidence_ids") or [] if i in ev]
                    if not eids and ev:           # an entry that cited none: the record's evidence for its figure or table
                        refs = {re.sub(r"\W", "", m.lower()) for m in re.findall(
                            r"(?:fig(?:ure)?|table|scheme)\.?\s*S?\d+[a-z]?", json.dumps(v), re.I)}
                        eids = [i for i, e in ev.items() if refs and any(
                            r_ in re.sub(r"\W", "", (str(i) + " " + str(e.get("locator") or "")).lower().replace("figure", "fig"))
                            for r_ in {x.replace("figure", "fig") for x in refs})] or list(ev)
                    num_ = v.get("value", v.get("lower"))
                    forms_ = {f"{num_:g}", str(num_)} if isinstance(num_, (int, float)) else set()
                    e0 = next((ev[i] for i in eids if any(f in str(ev[i].get("quote") or ev[i].get("transcription") or "")
                                                          for f in forms_)), {})   # the item that prints the number, if any
                    entries.append({"e": f"e{len(entries) + 1}", "record": n["id"], "label": n["label"], "from": f"{pk}.{key}",
                                    "value": {x: v[x] for x in ("value", "lower", "upper", "unit", "definition", "as_reported",
                                                                "stream", "target", "basis") if x in v},
                                    "quote": (e0.get("quote") or e0.get("transcription") or "")[:200],
                                    "locator": e0.get("locator"), "kinds": ks, "properties": ps, "eids": eids,
                                    "note": str(v.get("note") or "")[:160]})
        rt_file = folder / "work" / "reread_retype.json"
        rmap, by_name = {}, {}
        for e in entries:     # a free name that IS an offered property or kind name needs no model
            key_ = re.sub(r"[^a-z0-9]+", "_", e["from"].split(".", 1)[1].lower()).strip("_")
            if key_ in e["properties"]:
                by_name[e["e"]] = f"property {key_}"
            elif key_ in e["kinds"]:
                by_name[e["e"]] = key_
        entries_m = [e for e in entries if e["e"] not in by_name]
        if entries_m:
            if a.reuse_ops and rt_file.exists():
                rt = json.loads(rt_file.read_text())
                rmap, rcalls = rt.get("map", {}), rt.get("calls", [])
            else:
                rcalls = []
                kd = {k: qk_.get(k, {}).get("description", "")[:220] for e in entries_m for k in e["kinds"]}
                pdsc = {f"{e['label']}.{p_}": str(((desc["labels"].get(e["label"]) or {}).get("properties") or {}).get(p_, ""))[:260]
                        for e in entries_m for p_ in e["properties"]}
                rsys = ("A schema upgrade added quantity kinds and properties. An older curation recorded some values under "
                        "free names. For each value decide which added kind or property it IS, by its name, definition, "
                        "record and quote, or none. Answer JSON only.")
                for i0 in range(0, len(entries_m), 40):
                    part = entries_m[i0:i0 + 40]
                    rusr = "\n".join(
                        ["KINDS:"] + [f"- {k}: {d}" for k, d in sorted(kd.items())]
                        + ["PROPERTIES:"] + [f"- {k}: {d}" for k, d in sorted(pdsc.items())]
                        + ["", "VALUES (id | record | free name = value | definition | quote | may be):"]
                        + [f"{e['e']} | {short(e['record'])} ({e['label']}) | {e['from']} = "
                           f"{e['value'].get('value', str(e['value'].get('lower')) + '-' + str(e['value'].get('upper')))} "
                           f"{e['value'].get('unit', '')} | {e['value'].get('definition') or ''} | \"{e['quote']}\" | "
                           f"{', '.join(e['kinds'] + ['property ' + p_ for p_ in e['properties']])}" for e in part]
                        + ["", "A value is of a kind or property only when it is that quantity as defined (a d-spacing is an "
                           "interplanar spacing, a cell's area is the active area only when the source gives it as the "
                           "cell's or electrode's active/geometric area; a resistance of a membrane per area is an area-specific "
                           "resistance); never for a different quantity that shares the unit. "
                           'JSON: {"map": {"<id>": "<kind>" or "property <name>"}} listing only values that are one; omit the rest.'])
                    rc, ru = call(a.model, rsys, rusr, max_tokens=6000, extra={"chat_template_kwargs": {"reasoning_effort": a.effort}})
                    ru["stage"] = "retype"
                    rcalls.append(ru)
                    try:
                        rmap.update(parse_json(rc).get("map") or {})
                    except Exception as e_:
                        ru["error"] = f"answer not JSON: {e_}"
                rt_file.write_text(json.dumps({"map": rmap, "calls": rcalls}, ensure_ascii=False))
            log["calls"] += rcalls
        log["retype_offered"] = len(entries)
        rmap.update(by_name)
        for e in entries:
            to = str(rmap.get(e["e"]) or "").strip()
            if not to:
                continue
            n = nodes[e["record"]]
            props = n["props"]
            snapshot = json.dumps(props)
            pk, key = e["from"].split(".", 1)
            v = dict(props[pk][key])
            if not v.get("evidence_ids") and e.get("eids"):
                v["evidence_ids"] = e["eids"]
            op = {"op": "retype", "note": e.get("note", ""), "record": e["record"], "from": e["from"], "quote": e["quote"],
                  "page": page_of(e.get("locator") or "", pages) or "", **({"by": "name"} if e["e"] in by_name else {})}
            try:
                if to.startswith("property "):
                    p_ = to.split(" ", 1)[1]
                    if p_ not in e["properties"]:
                        refused.append((op, f"retype: {p_} not offered")); continue
                    op["property"] = p_
                    if str((desc["labels"][n["label"]]["properties"]).get(p_, "")).startswith("list["):
                        props.setdefault(p_, []).append(v)
                    else:
                        props[p_] = v
                else:
                    if to not in e["kinds"]:
                        refused.append((op, f"retype: {to} not offered")); continue
                    vid = prefix + "var/" + re.sub(r"[^a-z0-9_]+", "_", key.lower()).strip("_")
                    k_ = 2
                    while vid in nodes and (nodes[vid].get("props") or {}).get("quantity_kind") != to:
                        vid = f"{vid.rstrip('_0123456789')}_{k_}"; k_ += 1
                    if vid not in nodes:
                        node = {"id": vid, "label": "Variable", "props": {"name": key.replace("_", " "), "scale": "quantitative",
                                "quantity_kind": to, **({"definition": v["definition"]} if v.get("definition") else {})}}
                        doc["nodes"].append(node); nodes[vid] = node
                        op["_new_variable"] = vid
                    ids_ = {x.get("id") for x in props.get("result_values", []) if isinstance(x, dict)}
                    vid_v = re.sub(r"[^a-z0-9_]+", "_", key.lower()).strip("_")
                    while vid_v in ids_:
                        vid_v += "_2"
                    v = {"id": vid_v, "variable": vid, **{x: y for x, y in v.items() if x not in ("variable", "id")}}
                    props.setdefault("result_values", []).append(v)
                    op["property"], op["quantity_kind"] = "result_values", to
                del props[pk][key]
                if not props[pk]:
                    del props[pk]
                op["value"] = v
                errs = errors_of(n["id"])
                if errs:
                    n["props"] = json.loads(snapshot)
                    if op.get("_new_variable"):
                        doc["nodes"] = [x for x in doc["nodes"] if x["id"] != op["_new_variable"]]
                        nodes.pop(op["_new_variable"], None)
                    refused.append((op, "validation: " + errs[0].get("message", "")[:150]))
                else:
                    applied.append(op)
            except Exception as e_:
                n["props"] = json.loads(snapshot)
                if op.get("_new_variable"):
                    doc["nodes"] = [x for x in doc["nodes"] if x["id"] != op["_new_variable"]]
                    nodes.pop(op["_new_variable"], None)
                refused.append((op, f"malformed: {e_}"))

    # ---------------------------------------------------------------- 4 checker
    vals = [op for op in applied if op.get("op") in ("set_value", "add_value") or (op.get("op") == "retype" and op.get("by") != "name")]
    qk_all = spec["quantities"].get("kinds") or {}
    def what_of(op):
        """The property's contract, or the quantity kind of a result value, as the checker reads it."""
        v_ = op.get("value") if isinstance(op.get("value"), dict) else {}
        vk_ = ((nodes.get(v_.get("variable")) or {}).get("props") or {}).get("quantity_kind") if v_.get("variable") else None
        if vk_:
            return f"quantity kind {vk_}: {qk_all.get(vk_, {}).get('description', '')[:220]}"
        lbl = nodes[op["record"]]["label"]
        return str(contracts.get(lbl + "." + op["property"]) or ((desc["labels"].get(lbl) or {}).get("properties") or {}).get(op["property"], ""))[:260]
    if vals and a.checker:
        csys = ("You check values extracted from a paper. For each item decide: (1) the quote supports the value and unit "
                "exactly as given (a printed range is a range, not one end; each end of 20 kHz to 0.2 Hz has its own unit); (2) the value IS the stated quantity as its "
                "definition says, not another quantity sharing the unit (a reference or calibration value, a setting of a "
                "different part, a difference or change, a layer or component other than the one defined, a cell voltage "
                "for an overpotential); (3) it belongs to that record. A value with ± is a value with its uncertainty, not a range. "
                "A re-typed value (from <free name>) was curated and checked before, often read from a figure, so its quote "
                "need not print the number: judge only whether its free name, note, definition and quote make it the stated "
                "quantity and record. A category (an enum value such as a cell operation) needs only a quote that "
                "shows the category fits the record, read with the record's own description (a test of CO2 or water "
                "electroreduction is electrolytic; a test with no current or potential is neither); the quote need not "
                "use the category's word. ok only if all three hold. Answer JSON only: "
                '{"verdicts": [{"i": <n>, "ok": true|false, "why": "<one line>"}]}')
        def about(rid):   # a record's own description, for judging a category
            p_ = nodes[rid].get("props") or {}
            return "; ".join(f"{k}: {str(p_[k])[:90]}" for k in ("name", "test_kind", "experiment_kind", "technique",
                             "method", "approach", "goal", "description") if p_.get(k))[:300]
        line = lambda i, op: (f"{i}. record {op['record']} ({nodes[op['record']]['label']}"
                              f"{'; ' + about(op['record']) if 'scalar' in op or op.get('spread_from') else ''}"
                              f"{'; copied from ' + op['spread_from'] + ' as a condition stated for both' if op.get('spread_from') else ''}), property {op['property']} "
                         f"[{what_of(op)}]: "
                         f"value {json.dumps({k: v for k, v in op['value'].items() if k not in ('variable',)} if isinstance(op['value'], dict) else op['value'], ensure_ascii=False)}; "
                         f"{'(from ' + op['from'] + (', note: ' + op['note'] if op.get('note') else '') + ') ' if op.get('from') else ''}"
                         + (f"quote (p. {op.get('page')}): \"{op.get('quote')}\"" if op.get('quote') or op.get('op') != 'retype'
                            else "no quote: a reading the earlier curation made (figure or table)")
)
        verdicts = {}
        for b0 in range(0, len(vals), 40):          # in batches, so a long answer is never cut off
            cusr = "\n".join(line(i, vals[i]) for i in range(b0, min(b0 + 40, len(vals))))
            for try_ in range(2):
                try:
                    c2, u2 = call(a.checker, csys, cusr, max_tokens=6000, extra={"chat_template_kwargs": {"thinking": False}})
                except RuntimeError as e:
                    c2, u2 = "", {"model": a.checker, "error": str(e)}
                log["calls"].append(u2)
                try:
                    got = {v["i"]: v for v in parse_json(c2).get("verdicts", [])}
                    verdicts.update(got)
                    break
                except Exception:
                    log["checker_error"] = c2[:300]
        for i in range(len(vals)):                  # a value the checker gave no verdict on is not kept unchecked
            verdicts.setdefault(i, {"ok": False, "why": "no checker verdict"})
        for i, op in enumerate(vals):
            v = verdicts.get(i)
            if v and not v.get("ok"):
                n = nodes[op["record"]]
                if op["op"] == "retype":                 # put the value back under its free name
                    pk_, key_ = op["from"].split(".", 1)
                    if op["property"] == "result_values":
                        n["props"]["result_values"] = [x for x in n["props"].get("result_values", []) if x is not op["value"]]
                        if not n["props"]["result_values"]:
                            n["props"].pop("result_values")
                        old_v = {x: y for x, y in op["value"].items() if x not in ("id", "variable")}
                        if op.get("_new_variable"):
                            doc["nodes"] = [x for x in doc["nodes"] if x["id"] != op["_new_variable"]]
                            nodes.pop(op["_new_variable"], None)
                    else:
                        cur = n["props"].get(op["property"])
                        if isinstance(cur, list):
                            n["props"][op["property"]] = [x for x in cur if x is not op["value"]]
                            if not n["props"][op["property"]]:
                                n["props"].pop(op["property"])
                        else:
                            n["props"].pop(op["property"], None)
                        old_v = op["value"]
                    n["props"].setdefault(pk_, {})[key_] = old_v
                    applied.remove(op)
                    refused.append((op, "checker: " + str(v.get("why"))[:150]))
                    continue
                if op["op"] == "add_value":
                    lst_ = n["props"].get(op["property"], [])
                    tgt_ = json.loads(json.dumps(op.get("_stored", op["value"])))
                    i_ = next((i for i, x in enumerate(lst_) if x == tgt_), None)   # exactly that one entry
                    if i_ is not None:
                        lst_.pop(i_)
                    if not n["props"].get(op["property"]):
                        n["props"].pop(op["property"], None)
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
