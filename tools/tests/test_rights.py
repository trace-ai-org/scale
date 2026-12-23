"""Publication rights (scale.rights, `scale evidence`): every committed document is public; quoted source text
respects the copyright cap per source class; text beyond the cap is withheld as a digest and a length, and comes back
from one's own copy of the source text. All data here is synthetic."""

import json

import pytest

from conftest import REPO, as_project_data
from scale import pgraph, rights
from scale.cli import main
from scale.util import ScaleError, dump_yaml, load_doc, match_text, write_canonical

PAPER, BOOK, OPEN = "ex:t/source/paper", "ex:t/source/book", "ex:t/source/open"
# an invented source text, long enough for several quotes
TEXT = ("The zinc oxide catalyst was pressed into pellets and reduced in hydrogen at 300 °C for twelve hours. "
        "At 380 °C and 150 atm the conversion of carbon monoxide reached 6.2 per cent per pass. "
        "Above 420 °C the activity fell steadily, which the authors attribute to sintering of the oxide. "
        "A copper-free\npreparation behaved alike, so copper is not needed for the reaction at these pressures. ") * 3


def _doc(quotes):
    """A research-data document whose test node carries one evidence item per (source, quote, quantitative)."""
    nodes = [{"id": s, "label": "Source", "props": {"name": s, "kind": "article", "title": s, "year": 2026, "origin": "curated"}}
             for s in sorted((PAPER, BOOK, OPEN))]
    for i, (src, q, quant) in enumerate(quotes):
        props = {"name": f"claim {i}", "statement": "invented", "claim_kind": "finding", "origin": "reported",
                 "evidence": [{"source": src, "locator": f"p. {i + 1}", "kind": "text", "quote": q, "id": f"e{i}"}]}
        if quant:
            props["value"] = {"status": "present", "value": 6.2, "unit": "%", "evidence_ids": [f"e{i}"]}
        nodes.append({"id": f"ex:t/claim/{i}", "label": "Claim", "props": props})
    return {"directed": True, "multigraph": True, "graph": {"schema": "scale-catal", "data_status": "research_data"},
            "nodes": nodes, "links": []}


RIGHTS = {PAPER: {"class": "in_copyright", "licence": "all rights reserved", "basis": "invented"},
          BOOK: {"class": "restricted", "licence": "project only", "basis": "invented", "text_chars": 1000},
          OPEN: {"class": "open", "licence": "CC-BY-4.0", "basis": "invented"}}


def test_rights_files_are_checked(tmp_path):
    f = tmp_path / "rights.yaml"
    f.write_text(dump_yaml({"sources": RIGHTS}))
    assert rights.load_rights(f)[BOOK]["text_chars"] == 1000
    for bad, why in (({PAPER: {"class": "fair_use", "licence": "x", "basis": "y"}}, "class must be one of"),
                     ({PAPER: {"class": "open", "basis": "y"}}, "licence is required"),
                     ({PAPER: {"class": "open", "licence": "x", "basis": "y", "text_chars": 0}}, "positive integer"),
                     ({PAPER: {"class": "open", "licence": "x", "basis": "y", "share": 1}}, "keys are")):
        f.write_text(dump_yaml({"sources": bad}))
        with pytest.raises(ScaleError, match=why):
            rights.load_rights(f)
    sub = tmp_path / "a/b"
    sub.mkdir(parents=True)
    f.write_text(dump_yaml({"sources": RIGHTS}))
    assert rights.rights_file(sub / "doc.json", tmp_path) == f            # the nearest one above
    assert rights.rights_file(sub / "doc.json", sub) is None             # never above the repository root


def test_the_report_counts_distinct_characters_against_each_class_cap():
    long = "x" * 301
    doc = _doc([(PAPER, "the conversion of carbon monoxide", True), (PAPER, "conversion of carbon", False),   # contained
                (PAPER, "The Conversion of  carbon monoxide", False),                                          # equal, normalized
                (BOOK, long, False), (OPEN, long * 20, False)])
    rep = rights.report(doc, RIGHTS)
    s = rep["sources"]
    assert s[PAPER]["distinct_chars"] == len("the conversion of carbon monoxide") and s[PAPER]["cap"] == 4000
    assert s[BOOK]["cap"] == 100 and s[OPEN]["cap"] is None                  # 10 % of text_chars; open: no cap
    assert rep["violations"] == [f"{BOOK}: 1 quoted texts longer than 300 characters (longest 301)",
                                 f"{BOOK}: 301 distinct quoted characters; the cap is 100"]
    assert rep["unlisted"] == [] and not rep["ok"]
    rep = rights.report(doc, {OPEN: RIGHTS[OPEN]})                          # unknown sources count as in copyright
    assert rep["unlisted"] == [BOOK, PAPER] and rep["sources"][BOOK]["class"] == "in_copyright"


def test_limits_only_lower_the_cap_and_zero_keeps_no_text_of_a_source(tmp_path):
    """A rights file's limits (and a source's own quote_chars, source_chars) lower the caps of the sources in copyright;
    0 withholds every quote of such a source, and open sources keep theirs."""
    f = tmp_path / "rights.yaml"
    f.write_text(dump_yaml({"limits": {"quote_chars": 0, "source_chars": 0},
                            "sources": {**RIGHTS, BOOK: {**RIGHTS[BOOK], "quote_chars": 20, "source_chars": 50}}}))
    r = rights.load_rights(f)
    assert (r[PAPER]["quote_chars"], rights.limit(r[PAPER]), rights.item_limit(r[PAPER])) == (0, 0, 0)
    assert (rights.limit(r[BOOK]), rights.item_limit(r[BOOK])) == (50, 20)       # its own limits win over the file's
    assert rights.limit(r[OPEN]) is None and rights.item_limit(r[OPEN]) is None
    assert rights.limit({**RIGHTS[PAPER], "source_chars": 9000}) == 4000          # never above the cap
    doc = _doc([(PAPER, "the conversion of carbon monoxide", True), (OPEN, "reached 6.2 per cent per pass", True)])
    rep = rights.report(doc, r)
    assert rep["violations"] == [f"{PAPER}: 1 quoted texts longer than 0 characters (longest 33)",
                                 f"{PAPER}: 33 distinct quoted characters; the cap is 0"]
    capped, summary = rights.cap(doc, r)
    assert summary["sources"][PAPER]["withheld"] == 1 and summary["sources"][OPEN]["kept"] == 1
    assert rights.report(capped, r)["ok"]
    for bad in ({"limits": {"quote_chars": -1}, "sources": {}}, {"limits": {"chars": 0}, "sources": {}},
                {"sources": {PAPER: {**RIGHTS[PAPER], "source_chars": True}}}):
        f.write_text(dump_yaml(bad))
        with pytest.raises(ScaleError, match="limits|source_chars|quote_chars"):
            rights.load_rights(f)


def test_cap_keeps_quantitative_evidence_first_then_shorter_and_withholds_the_rest():
    q = [TEXT[0:60], TEXT[100:150], TEXT[200:230], TEXT[250:400]]          # 60, 50, 30, 150 characters
    doc = _doc([(BOOK, q[0], True), (BOOK, q[1], False), (BOOK, q[2], False), (BOOK, q[3], False), (OPEN, TEXT[:500], False)])
    capped, rep = rights.cap(doc, RIGHTS)                                    # BOOK's cap: 100 distinct characters
    kept = {n["id"]: n["props"]["evidence"][0].get("quote") for n in capped["nodes"] if n["label"] == "Claim"}
    assert kept["ex:t/claim/0"] == q[0] and kept["ex:t/claim/2"] == q[2]     # quantitative first (60), then shortest (30)
    assert kept["ex:t/claim/1"] is None and kept["ex:t/claim/3"] is None     # 50 and 150 would pass the cap
    assert kept["ex:t/claim/4"] == TEXT[:500]                                # an open source is not capped
    assert rep["sources"][BOOK] == {"class": "restricted", "cap": 100, "kept": 2, "withheld": 2,
                                    "distinct_chars_before": 290, "distinct_chars_after": 90}
    ev = next(n for n in capped["nodes"] if n["id"] == "ex:t/claim/1")["props"]["evidence"][0]
    h, n = rights.digest(q[1])
    assert ev["note"] == f"quote withheld: sha256:{h} chars:{n}" and set(ev) == {"source", "locator", "kind", "id", "note"}
    assert rights.report(capped, RIGHTS)["ok"]                               # the capped document passes
    assert rights.cap(doc, RIGHTS)[0] == capped                              # deterministic
    assert "quote" in doc["nodes"][4]["props"]["evidence"][0]                # the input is left as it was


def test_withheld_text_is_valid_under_the_schema_and_keeps_an_earlier_note():
    from conftest import EXAMPLES, spec_of
    doc = as_project_data(load_doc(EXAMPLES / "scale-catal/example.json"))
    spec = spec_of(doc)                                                     # the version the example pins
    test = next(n for n in doc["nodes"] if n["label"] == "CatalyticTest")
    src = test["props"]["evidence"][0]["source"]
    test["props"]["evidence"][0]["quote"] = "q" * 400                       # a quote over the cap
    capped, _ = rights.cap(doc, {src: {"class": "in_copyright", "licence": "x", "basis": "y"}})
    ev = next(n for n in capped["nodes"] if n["label"] == "CatalyticTest")["props"]["evidence"][0]
    assert ev["note"].startswith(test["props"]["evidence"][0]["note"] + "; quote withheld: sha256:") and "quote" not in ev
    assert pgraph.validate(capped, spec).errors == []


def test_rehydrate_restores_the_text_from_ones_own_copy():
    q = ["reduced in hydrogen at 300 °C", "copper-free preparation behaved alike", TEXT[105:180]]
    doc = _doc([(PAPER, q[0], False), (PAPER, q[1], False), (PAPER, q[2], True)])
    capped, rep = rights.cap(doc, {PAPER: {"class": "in_copyright", "licence": "x", "basis": "y", "text_chars": 600}})
    assert rep["sources"][PAPER]["kept"] == 1                                 # a cap of 60: the 75-character quote and
    #                                                                           29 + 37 do not fit; 29 does
    capped, _ = rights.cap(doc, {PAPER: {"class": "in_copyright", "licence": "x", "basis": "y", "text_chars": 10}})
    full, rep = rights.rehydrate(capped, {PAPER: TEXT})
    assert rep == {"restored": 3, "unresolved": [], "ok": True}
    for i, quote in enumerate(q):
        ev = next(n for n in full["nodes"] if n["id"] == f"ex:t/claim/{i}")["props"]["evidence"][0]
        assert match_text(ev["quote"]) == match_text(quote) and "note" not in ev
    assert "copper-free preparation" in json.dumps(full)                    # the line break comes back as a space
    _, rep = rights.rehydrate(capped, {PAPER: "an unrelated text"})
    assert not rep["ok"] and {u["why"] for u in rep["unresolved"]} == {"not found in the source text"}
    _, rep = rights.rehydrate(capped, {})
    assert {u["why"] for u in rep["unresolved"]} == {"no source text"}


def test_rehydrate_finds_text_with_decomposed_accents():
    """Text extraction often writes an accent as a base letter and a combining mark; the checker's normalization
    composes them, and so must the window rehydrate slides over the source text."""
    text = "The pellets were calcined at 500 C in cafe\u0301 air, then the \u039f\u03a3 sample was \u1100\u1161 reduced. " * 2
    quotes = ["calcined at 500 C in cafe\u0301 air", "calcined at 500 C in caf\u00e9 air, then",   # decomposed, composed
              "the \u039f\u03a3 sample", "\u1100\u1161 reduced"]                                 # a final sigma; Hangul jamo
    doc = _doc([(PAPER, q, False) for q in quotes])
    for q in quotes:
        assert match_text(q) in match_text(text)                                 # the checker accepts each
    capped, rep = rights.cap(doc, {PAPER: {"class": "in_copyright", "licence": "x", "basis": "y", "text_chars": 10}})
    assert rep["sources"][PAPER]["withheld"] == len(quotes)
    full, rep = rights.rehydrate(capped, {PAPER: text})
    assert rep == {"restored": len(quotes), "unresolved": [], "ok": True}
    for i, quote in enumerate(quotes):
        ev = next(n for n in full["nodes"] if n["id"] == f"ex:t/claim/{i}")["props"]["evidence"][0]
        assert match_text(ev["quote"]) == match_text(quote)
    assert next(n for n in full["nodes"] if n["id"] == "ex:t/claim/0")["props"]["evidence"][0]["quote"] == quotes[0]


def test_the_cli_caps_reports_and_rehydrates(tmp_path, capsys):
    d = tmp_path / "ex"
    d.mkdir()
    (d / "rights.yaml").write_text(dump_yaml({"sources": {**RIGHTS, PAPER: {"class": "in_copyright", "licence": "x", "basis": "y",
                                                                             "text_chars": 100}}}))
    doc = _doc([(PAPER, TEXT[0:40], True), (PAPER, TEXT[100:160], False)])
    write_canonical(d / "doc.json", doc)
    texts = tmp_path / "texts"
    texts.mkdir()
    (texts / "paper.txt").write_text(TEXT)                                   # <last segment of the source id>.txt
    assert main(["evidence", "report", str(d / "doc.json")]) == 1           # 100 distinct characters; the cap is 10
    capsys.readouterr()
    assert main(["evidence", "cap", str(d / "doc.json"), "-o", str(d / "capped.json")]) == 0
    assert json.loads(capsys.readouterr().out)["withheld"] == 2
    assert main(["evidence", "report", str(d / "capped.json")]) == 0
    assert main(["evidence", "rehydrate", str(d / "capped.json"), "--texts", str(texts), "-o", str(d / "back.json")]) == 0
    back = load_doc(d / "back.json")
    assert [match_text(n["props"]["evidence"][0]["quote"]) for n in back["nodes"] if n["label"] == "Claim"] == \
        [match_text(TEXT[0:40]), match_text(TEXT[100:160])]


def test_committed_documents_are_public_and_respect_the_cap(tmp_path):
    assert rights.access_problems(REPO) == [] and len(rights.committed_documents(REPO)) > 30
    res = rights.copyright_check(REPO)
    assert res["ok"], res["problems"]
    # a contribution's pull request adds graphs/catal-commons/incoming/<name>.json, which the checks hold to no quote
    # kept (test_a_contribution_waiting_in_incoming_...); the intake folds it in and empties incoming/
    assert [d["document"] for d in res["documents"] if "/incoming/" not in d["document"]] == ["domain/tests/fixtures/invalid/research-data-without-stewardship.json",
                                                     "graphs/catal-commons", "graphs/methanol-synthesis-pre1966",   # graphs kept as parts
                                                     "tools/tests/fixtures/review-quality/uq.clean.graph.json",   # quotes table cells
                                                     "tools/tests/fixtures/review-quality/uq.digit-slip.counterexample.json",
                                                     "tools/tests/fixtures/review-quality/uq.wrong-column.counterexample.json",
                                                     "tools/tests/fixtures/upgrade/methanol-public-0.2.0"]   # an old curation
    # a project's document, or a research document without rights, is found
    repo = tmp_path / "repo"
    (repo / "x").mkdir(parents=True)
    from conftest import EXAMPLES
    ex = load_doc(EXAMPLES / "scale-catal/example.json")
    write_canonical(repo / "x/public.json", ex)
    write_canonical(repo / "x/project.json", as_project_data(ex))
    hidden = json.loads(json.dumps(ex))
    hidden["nodes"][1]["props"]["stewardship"] = {"access": "institution"}
    write_canonical(repo / "x/one-record.json", hidden)
    write_canonical(repo / "work/local.json", as_project_data(ex))          # local material is not committed
    probs = rights.access_problems(repo)
    assert len(probs) == 3 and probs[0].startswith("x/one-record.json: 1 records are not public")
    assert probs[1] == "x/project.json: the graph's stewardship access is project"
    # a missing access is not public: SCALE's own visibility rule reads it as institution, and hides the document
    # from the public; so the check asks for an explicit access: public, on the graph or on every record
    from scale.pgraph import filter_for
    unstated = json.loads(json.dumps(ex))
    del unstated["graph"]["stewardship"]
    for r in unstated["nodes"] + unstated["links"]:
        r.get("props", {}).pop("stewardship", None)
    assert filter_for(unstated, [], "2026-10-04")["nodes"] == []           # what the tools show the public of it
    write_canonical(repo / "y/unstated.json", unstated)
    assert rights.access_problems(repo, [repo / "y/unstated.json"]) == [
        "y/unstated.json: the graph states no stewardship access (read as institution); declare access: public",
        f"y/unstated.json: {len(ex['nodes']) + len(ex['links'])} records are not public (e.g. {ex['nodes'][0]['id']})"]
    for r in unstated["nodes"] + unstated["links"]:                         # every record public on its own: still
        r.setdefault("props", {})["stewardship"] = {"access": "public"}     # the graph's own default is missing
    write_canonical(repo / "y/unstated.json", unstated)
    assert rights.access_problems(repo, [repo / "y/unstated.json"]) == [
        "y/unstated.json: the graph states no stewardship access (read as institution); declare access: public"]
    unstated["graph"]["stewardship"] = {"access": "public"}
    write_canonical(repo / "y/unstated.json", unstated)
    assert rights.access_problems(repo, [repo / "y/unstated.json"]) == []
    assert rights.copyright_check(repo)["problems"] == ["x/project.json: research data without a rights.yaml in its folder or above"]
    (repo / "x/rights.yaml").write_text(dump_yaml({"sources": {}}))
    assert rights.copyright_check(repo)["problems"] == [
        "x/project.json: source ex:exmpl/thermo/source/invented-paper has no entry in x/rights.yaml"]


def test_a_contribution_waiting_in_incoming_needs_no_rights_entry_but_keeps_no_quote(tmp_path):
    """The graph explorer's Contribute opens a pull request that adds graphs/catal-commons/incoming/<name>.json and
    nothing else (the intake refuses any other file, rights.yaml included): its source has no rights entry until the
    intake folds it in. The checks on that pull request hold its source to what the intake applies, in copyright with
    no quote kept, whatever the folder's limits: a graph whose quotes are withheld passes, one quoting even a few
    words of its source does not."""
    repo = tmp_path / "repo"
    (repo / "g/incoming").mkdir(parents=True)
    (repo / "g/rights.yaml").write_text(dump_yaml({"sources": {}}))         # no limits: the default caps elsewhere
    doc = _doc([(PAPER, TEXT[0:40], True)])                                # 40 characters: within the default caps
    held = rights.cap(doc, {PAPER: rights.INTAKE_RIGHTS})[0]
    assert rights.report(held, {})["sources"][PAPER]["quoted_items"] == 0
    write_canonical(repo / "g/incoming/paper.json", held)
    assert rights.copyright_check(repo)["problems"] == []
    write_canonical(repo / "g/incoming/paper.json", doc)                   # the source's words kept: refused
    assert rights.copyright_check(repo)["problems"] == [
        f"g/incoming/paper.json: {PAPER}: 1 quoted texts longer than 0 characters (longest 40)",
        f"g/incoming/paper.json: {PAPER}: 40 distinct quoted characters; the cap is 0"]
    (repo / "g/incoming/paper.json").unlink()
    write_canonical(repo / "g/other/paper.json", held)                     # anywhere else an entry is still needed
    assert rights.copyright_check(repo)["problems"] == [
        f"g/other/paper.json: source {s} has no entry in g/rights.yaml" for s in sorted((PAPER, BOOK, OPEN))]
    assert rights.awaiting_intake("graphs/catal-commons/incoming/x.json", "graphs/catal-commons/rights.yaml")
    assert not rights.awaiting_intake("g/incoming/paper.json", "rights.yaml")
    assert not rights.awaiting_intake("g/incoming/deeper/paper.json", "g/rights.yaml")


def _lic(url, version="vor", start=(2024, 11, 29)):
    """One entry of a Crossref record's ``license`` list, as Crossref writes it."""
    return {"URL": url, "content-version": version, "delay-in-days": 0, "start": {"date-parts": [list(start)]}}


CC_BY, BY_NC_ND = "https://creativecommons.org/licenses/by/4.0", "https://creativecommons.org/licenses/by-nc-nd/4.0"


def test_a_dois_crossref_record_lets_catal_commons_keep_quotes_only_under_cc_by_or_the_public_domain():
    """catal-commons's records are CC-BY-4.0, so it keeps a contributed source's text only under a licence that passes
    through it: the public domain or CC BY, for the published text (not a manuscript, nor text mining alone), in force
    today. Any other record, or none, leaves the source in copyright, and says why."""
    today, doi = "2026-12-21", "10.9999/x.1"
    def rr(*lics):
        return rights.registry_rights({"DOI": doi, "license": list(lics)}, doi, today)
    entry, why = rr(_lic(CC_BY, "tdm"), _lic(CC_BY))                          # as Springer Nature writes it
    assert entry == {"class": "open", "licence": CC_BY,
                     "basis": f"the licence Crossref records with the DOI ({doi}) for the published text, read on {today}"}
    assert why == f"Crossref records {CC_BY} for its published text"
    assert rr(_lic("https://creativecommons.org/publicdomain/zero/1.0/"))[0]["class"] == "public_domain"
    assert rr({"URL": CC_BY})[0]["class"] == "open"                         # no version stated: it applies
    for lics, said in (([_lic(BY_NC_ND, "tdm"), _lic(BY_NC_ND)], f"Crossref records {BY_NC_ND} for its published text, "
                                                                  "not the public domain or CC BY"),
                       ([_lic("https://creativecommons.org/licenses/by-sa/4.0/")], "not the public domain or CC BY"),
                       ([_lic(CC_BY), _lic(BY_NC_ND)], "not the public domain or CC BY"),     # one of two: not enough
                       ([_lic("https://www.elsevier.com/tdm/userlicense/1.0/", "tdm"), _lic(CC_BY, "tdm")],
                        "Crossref records no licence of its published text"),
                       ([_lic(CC_BY, "am")], "Crossref records no licence of its published text"),   # a manuscript's
                       ([_lic(CC_BY, start=(2027, 6, 1))], "Crossref records no licence of its published text"),  # embargo
                       ([], "Crossref records no licence of its published text")):
        entry, why = rr(*lics)
        assert entry is None and said in why, lics
    assert rights.registry_rights(None, doi, today) == (None, "Crossref did not answer for its DOI")
    assert rights.reusable_class(f"{CC_BY}; https://creativecommons.org/publicdomain/mark/1.0/") == "open"
    assert rights.reusable_class("") is None
    assert rights.doi_of({"props": {"identifiers": {"doi": "https://doi.org/10.1038/S41467-024-54590-7."}}}) \
        == "10.1038/s41467-024-54590-7"


def test_one_licence_rule_holds_every_route_into_the_commons():
    """The rule reads a licence as Crossref writes it (a URL), as Unpaywall does (cc-by) and as an SPDX id; whatever
    route brings a source (the explorer, the intake, scale graph contribute, the web service), commons_rights holds an
    ``open`` entry to it: under CC BY it stays open and keeps its quotes, under any other licence it is in copyright
    in the commons. A public-domain entry passes whatever its licence text, since a person or the licence found it so
    (the methanol graph's pre-1931 articles name no licence); the capped classes pass as they are."""
    for lic in (CC_BY, "cc-by", "CC-BY-4.0", "CC BY 4.0", f"{CC_BY}; {CC_BY}"):
        assert rights.reusable_class(lic) == "open", lic
    for lic in ("cc0", "CC0-1.0", "public-domain", "https://creativecommons.org/publicdomain/zero/1.0/"):
        assert rights.reusable_class(lic) == "public_domain", lic
    for lic in (BY_NC_ND, "cc-by-nc", "CC-BY-NC-ND-4.0", "https://creativecommons.org/licenses/by-sa/4.0/",
                "implied-oa", "publisher-specific-oa", f"{CC_BY}; https://www.elsevier.com/tdm/userlicense/1.0/"):
        assert rights.reusable_class(lic) is None, lic
    by = {"class": "open", "licence": CC_BY, "basis": "licences recorded with the DOI", "text_chars": 9}
    assert rights.commons_rights(by) == by
    nd = rights.commons_rights({**by, "licence": BY_NC_ND})
    assert nd["class"] == "in_copyright" and nd["licence"] == BY_NC_ND and nd["text_chars"] == 9
    assert nd["basis"].startswith("licences recorded with the DOI; its licence (") and "CC-BY-4.0" in nd["basis"]
    assert rights.commons_rights({"class": "open", "licence": "", "basis": "b"})["class"] == "in_copyright"
    pd = {"class": "public_domain", "licence": "no verified publisher licence", "basis": "first published 1927"}
    patent = {"class": "public_domain", "licence": "US patent; not subject to copyright", "basis": "US patent"}
    for entry in (pd, patent, {**pd, "licence": f"cc0; {CC_BY}"}, rights.INTAKE_RIGHTS,
                  {"class": "synthetic", "licence": "x", "basis": "y"}):
        assert rights.commons_rights(entry) == entry
    # a public-domain class beside another Creative Commons licence is not taken at its word
    mixed = rights.commons_rights({**pd, "licence": f"https://creativecommons.org/publicdomain/zero/1.0/; {BY_NC_ND}"})
    assert mixed["class"] == "in_copyright" and "names one that is not CC BY" in mixed["basis"]
    # a manuscript copy's licence is the reader's to quote under, not the published text's: alone it keeps nothing
    for lic in ("cc-by (accepted manuscript)", "cc0 (submitted manuscript)"):
        assert rights.reusable_class(lic) is None, lic
        am = rights.commons_rights({**by, "licence": lic})
        assert am["class"] == "in_copyright" and "a manuscript copy's, not its published text's" in am["basis"]
    assert rights.reusable_class(f"{CC_BY}; cc-by-nc (accepted manuscript)") == "open"
    assert rights.reusable_class(f"{BY_NC_ND}; cc-by (accepted manuscript)") is None
    msg = {"license": [_lic(CC_BY, "tdm"), _lic(BY_NC_ND, "am"), _lic(CC_BY), _lic(CC_BY, start=(2030, 1, 1)),
                       {"URL": "https://creativecommons.org/licenses/by/3.0/"}]}
    assert rights.published_licences(msg, "2026-12-21") == [CC_BY, "https://creativecommons.org/licenses/by/3.0/"]
    assert rights.published_licences(None, "2026-12-21") == rights.published_licences([1], "2026-12-21") == []


def test_a_contribution_waiting_in_incoming_keeps_its_quotes_when_it_states_cc_by_with_a_doi(tmp_path):
    """The graph explorer's Contribute keeps a source's quotes when Crossref records it under CC BY, and its Source then
    states that licence: the checks on its pull request hold it to the licence it states, which the intake reads again
    from Crossref before folding it in. A licence that is not CC BY or public domain, or one stated without a DOI, is
    held as before: in copyright, no quote kept."""
    repo = tmp_path / "repo"
    (repo / "g/incoming").mkdir(parents=True)
    (repo / "g/rights.yaml").write_text(dump_yaml({"limits": {"quote_chars": 0, "source_chars": 0}, "sources": {}}))
    doc = _doc([(PAPER, TEXT[0:40], True)])
    def stating(**props):
        d = json.loads(json.dumps(doc))
        d["nodes"] = [{**n, "props": {**n["props"], **props}} if n["id"] == PAPER else n for n in d["nodes"]]
        return d
    write_canonical(repo / "g/incoming/paper.json", stating(doi="10.9999/x.1", licence=CC_BY))
    assert rights.copyright_check(repo)["problems"] == []
    for claim in ({"doi": "10.9999/x.1", "licence": BY_NC_ND}, {"licence": CC_BY}, {"doi": "10.9999/x.1"}):
        write_canonical(repo / "g/incoming/paper.json", stating(**claim))
        assert rights.copyright_check(repo)["problems"][-1] == f"g/incoming/paper.json: {PAPER}: 40 distinct quoted characters; the cap is 0", claim
    (repo / "g/incoming/paper.json").unlink()
    write_canonical(repo / "g/other/paper.json", stating(doi="10.9999/x.1", licence=CC_BY))    # elsewhere: an entry
    assert f"g/other/paper.json: source {PAPER} has no entry in g/rights.yaml" in rights.copyright_check(repo)["problems"]


def test_mixed_documents_are_held_to_the_cap_and_synthetic_examples_are_not(tmp_path, capsys):
    repo = tmp_path / "repo"
    (repo / "x").mkdir(parents=True)
    doc = _doc([(PAPER, TEXT[0:301], True)])                                # one quote over 300 characters
    doc["graph"]["data_status"] = "mixed"
    write_canonical(repo / "x/doc.json", doc)
    args = ["--repo", str(repo), "evidence", "report", "--all"]
    assert main(args) == 1                                                 # no rights file
    assert json.loads(capsys.readouterr().out)["problems"] == [
        "x/doc.json: research data without a rights.yaml in its folder or above"]
    (repo / "x/rights.yaml").write_text(dump_yaml({"sources": RIGHTS}))
    assert main(args) == 1                                                 # over the cap
    assert json.loads(capsys.readouterr().out)["problems"] == [
        f"x/doc.json: {PAPER}: 1 quoted texts longer than 300 characters (longest 301)"]
    doc["graph"]["data_status"] = "synthetic_example"                     # invented text: no cap
    write_canonical(repo / "x/doc.json", doc)
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["documents"] == []


def test_scale_check_runs_the_access_and_cap_checks():
    from scale.devcheck import check_steps
    cmds = {s["name"]: [c[c.index("--repo") + 2:] for c in s["cmds"]] for s in check_steps(REPO, fast=True)
            if all("--repo" in c for c in s["cmds"])}                    # the scale commands (not reuse lint)
    assert cmds["every committed document is public (stewardship access)"] == [["evidence", "access"]]
    assert cmds["quoted text respects the copyright cap"] == [["evidence", "report", "--all"]]


def _gaps(*instances):
    return {"corpus": "corpus/new", "sample": 2, "themes": [
        {"title": "Reactor volume", "cannot_express": "the volume of the catalyst bed", "why_it_matters": "space velocity",
         "instances": list(instances)}]}


def test_a_gap_report_leaves_the_data_repository_only_within_the_cap(tmp_path, capsys, monkeypatch):
    """A gap report from a data repository is posted here only after this deterministic check."""
    ok = rights.gap_report(_gaps({"source": OPEN, "locator": "Table 1", "quote": TEXT[:300]},
                                 {"source": PAPER, "locator": "p. 2, cc @ada"}), RIGHTS)
    assert ok["ok"] and ok["quoted_chars"] == {OPEN: 300}
    assert "### 1. Reactor volume" in ok["markdown"] and "p. 2, cc @​ada" in ok["markdown"]
    # every class is held to 300 characters a quote (an issue reaches more readers than the data repository)
    bad = rights.gap_report(_gaps({"source": OPEN, "locator": "Table 1", "quote": TEXT[:301]}), RIGHTS)
    assert not bad["ok"] and bad["markdown"] is None and "the quote has 301 characters; at most 300" in bad["problems"][0]
    # the restricted source's cap is 10 % of its 1,000 characters
    two = [{"source": BOOK, "locator": f"p. {i}", "quote": TEXT[i * 80:i * 80 + 80]} for i in range(2)]
    assert "source ex:t/source/book: 160 distinct quoted characters; the cap is 100" in rights.gap_report(_gaps(*two), RIGHTS)["problems"]
    assert "no entry in the rights file" in rights.gap_report(_gaps({"source": "ex:t/source/x", "locator": "p. 1"}), RIGHTS)["problems"][0]
    extra = _gaps({"source": OPEN, "locator": "p. 1"})
    extra["records"] = [{"id": "x"}]                               # nothing rides along in another field
    assert rights.gap_report(extra, RIGHTS)["problems"] == ["a gap report holds corpus, sample and themes, nothing else"]
    long = _gaps({"source": OPEN, "locator": "p. 1"})
    long["themes"][0]["cannot_express"] = TEXT
    assert "at most 1000" in rights.gap_report(long, RIGHTS)["problems"][0]
    # the CLI finds the corpus's rights.yaml and writes the Markdown only when the report passes
    monkeypatch.chdir(tmp_path)
    (tmp_path / "corpus/new").mkdir(parents=True)
    (tmp_path / "corpus/rights.yaml").write_text(dump_yaml({"sources": RIGHTS}))
    write_canonical(tmp_path / "ok.json", _gaps({"source": OPEN, "locator": "Table 1", "quote": TEXT[:100]}))
    write_canonical(tmp_path / "bad.json", _gaps({"source": OPEN, "locator": "Table 1", "quote": TEXT[:400]}))
    assert main(["evidence", "gap-report", "ok.json", "--corpus", "corpus/new", "-o", "ok.md"]) == 0
    assert (tmp_path / "ok.md").read_text().startswith("Corpus `corpus/new`, sample 2: 1 gap theme.")
    assert main(["evidence", "gap-report", "bad.json", "--corpus", "corpus/new", "-o", "bad.md"]) == 1
    assert not (tmp_path / "bad.md").exists()
    capsys.readouterr()


def test_a_source_of_its_own_rights_file_is_read_with_the_folders(tmp_path):
    """``rights/<slug>.yaml`` beside a rights file gives one source's entry: it takes the folder's limits, may not set
    its own, and a source with two entries is refused rather than one chosen."""
    f, own = tmp_path / "rights.yaml", tmp_path / "rights" / "p.yaml"
    e = {"class": "in_copyright", "licence": "x", "basis": "y"}
    f.write_text(dump_yaml({"limits": {"quote_chars": 0}, "sources": {BOOK: e}}))
    own.parent.mkdir()
    own.write_text(dump_yaml({"sources": {PAPER: e}}))
    assert rights.load_rights(f) == {BOOK: {"quote_chars": 0, **e}, PAPER: {"quote_chars": 0, **e}}
    for bad, why in (({"sources": {BOOK: e}}, "has a rights entry already"),
                     ({"limits": {"quote_chars": 300}, "sources": {PAPER: e}}, "nothing else"),
                     ({PAPER: e}, "nothing else"), (None, "nothing else"),
                     ({"sources": {PAPER: {"class": "in_copyright"}}}, "licence is required")):
        own.write_text(dump_yaml(bad))
        with pytest.raises(ScaleError, match=why):
            rights.load_rights(f)
